"""Parsers de documentos.

Cada parser convierte un archivo en un `SourceDocument` con texto plano y,
cuando puede, con estructura (`DocumentSection`). La estructura no es un
adorno: es lo que después le permite al chunker cortar por límites con
sentido y a la cita decir "sección 3.2" en vez de "fragmento 17".

**Formatos nativos** (sin dependencias nuevas): TXT, Markdown, JSON, CSV/TSV
y código fuente.

**Formatos que requieren una librería** (PDF, DOCX, XLSX): siguen el patrón
que exige el proyecto para integraciones que todavía no se pueden cumplir —
interfaz limpia, adaptador real, y si la dependencia falta se levanta
`MissingDependencyError` diciendo **exactamente** qué instalar. Nunca se
devuelve un documento vacío ni un texto inventado haciendo de cuenta que se
pudo leer: un PDF que no se pudo abrir tiene que fallar ruidosamente, porque
un chunk vacío indexado como si fuera el contenido del PDF es una mentira
que después se cita con confianza.
"""

from __future__ import annotations

import csv
import io
import json
import re
from abc import ABC, abstractmethod
from pathlib import Path

from app.core.logging_setup import get_logger
from app.knowledge.documents import DocumentSection, SourceDocument, provenance_for_path

log = get_logger("parsers")

#: Tamaño máximo por defecto de un archivo a ingerir (10 MB). Un archivo más
#: grande casi siempre es un binario mal clasificado o un log gigante, y
#: cargarlo entero en memoria para embeberlo no termina bien.
MAX_FILE_BYTES = 10 * 1024 * 1024

_CODE_SUFFIXES = {
    ".py": "text/x-python", ".js": "text/javascript", ".ts": "text/typescript",
    ".java": "text/x-java", ".go": "text/x-go", ".rs": "text/x-rust",
    ".c": "text/x-c", ".cpp": "text/x-c++", ".cs": "text/x-csharp",
    ".rb": "text/x-ruby", ".php": "text/x-php", ".sh": "text/x-sh",
    ".sql": "text/x-sql", ".html": "text/html", ".css": "text/css",
    ".yml": "text/yaml", ".yaml": "text/yaml", ".toml": "text/toml",
}


class ParserError(Exception):
    """El archivo existe pero no se pudo interpretar."""


class MissingDependencyError(ParserError):
    """Falta una librería opcional. El mensaje siempre dice cómo instalarla —
    un error accionable, no un "no soportado" a secas."""

    def __init__(self, formato: str, paquete: str) -> None:
        super().__init__(
            f"Para ingerir archivos {formato} falta la librería '{paquete}'. "
            f"Instalala con: pip install {paquete}"
        )
        self.formato = formato
        self.paquete = paquete


class DocumentParser(ABC):
    """Contrato de un parser. Mismo espíritu que `app/interfaces/tool.py`:
    angosto a propósito, para que agregar un formato nuevo sea una clase y
    una línea en el registro."""

    media_type: str = "text/plain"

    @abstractmethod
    def supports(self, path: Path) -> bool: ...

    @abstractmethod
    def parse(self, path: Path) -> SourceDocument: ...

    @staticmethod
    def _read_text(path: Path) -> str:
        """Lectura tolerante a codificación.

        UTF-8 primero; si falla, latin-1, que nunca lanza. Un documento con
        acentos rotos sigue siendo mucho más útil que ninguno — y el caso es
        real: archivos viejos de Windows en cp1252."""
        try:
            return path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            log.info("[Parser] %s no es UTF-8 — releyendo como latin-1.", path.name)
            return path.read_text(encoding="latin-1")


class TextParser(DocumentParser):
    """TXT y cualquier texto plano sin estructura conocida."""

    media_type = "text/plain"
    SUFFIXES = {".txt", ".text", ".log", ".rst"}

    def supports(self, path: Path) -> bool:
        return path.suffix.lower() in self.SUFFIXES

    def parse(self, path: Path) -> SourceDocument:
        texto = self._read_text(path)
        return SourceDocument(
            title=path.stem,
            text=texto,
            provenance=provenance_for_path(path),
            media_type=self.media_type,
            metadata={"filename": path.name},
        )


class MarkdownParser(DocumentParser):
    """Markdown, con detección real de encabezados.

    Los encabezados se vuelven `DocumentSection`, así que un fragmento
    recuperado puede citarse como "arquitectura.md › 3. Seguridad" en vez de
    "arquitectura.md, fragmento 17"."""

    media_type = "text/markdown"
    SUFFIXES = {".md", ".markdown", ".mdx"}
    _HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*$", re.MULTILINE)
    _FRONTMATTER = re.compile(r"\A---\r?\n(.*?)\r?\n---\r?\n?", re.DOTALL)

    def supports(self, path: Path) -> bool:
        return path.suffix.lower() in self.SUFFIXES

    def parse(self, path: Path) -> SourceDocument:
        crudo = self._read_text(path)
        # El frontmatter YAML es metadata, no cuerpo: indexarlo mete claves
        # sueltas ("tipo: proyecto") en los resultados de búsqueda.
        cuerpo = self._FRONTMATTER.sub("", crudo)
        secciones = self._sections(cuerpo)
        titulo = secciones[0].title if secciones and secciones[0].level == 1 else path.stem
        return SourceDocument(
            title=titulo,
            text=cuerpo,
            provenance=provenance_for_path(path),
            media_type=self.media_type,
            sections=secciones,
            metadata={"filename": path.name, "headings": len(secciones)},
        )

    @classmethod
    def _sections(cls, texto: str) -> tuple[DocumentSection, ...]:
        matches = list(cls._HEADING.finditer(texto))
        if not matches:
            return ()
        secciones: list[DocumentSection] = []
        for i, match in enumerate(matches):
            fin = matches[i + 1].start() if i + 1 < len(matches) else len(texto)
            secciones.append(
                DocumentSection(
                    title=match.group(2),
                    body=texto[match.end():fin].strip(),
                    level=len(match.group(1)),
                    start=match.start(),
                )
            )
        return tuple(secciones)


class JsonParser(DocumentParser):
    """JSON: se aplana a `clave.subclave: valor` en vez de indexar el JSON
    crudo.

    Un embedding de `{"database": {"engine": "postgres"}}` con llaves y
    comillas se parece a cualquier otro JSON; uno de
    `database.engine: postgres` se parece a la pregunta "¿qué base de datos
    usa?", que es lo que alguien va a preguntar."""

    media_type = "application/json"
    SUFFIXES = {".json", ".jsonl"}

    def supports(self, path: Path) -> bool:
        return path.suffix.lower() in self.SUFFIXES

    def parse(self, path: Path) -> SourceDocument:
        crudo = self._read_text(path)
        try:
            datos = json.loads(crudo)
        except json.JSONDecodeError as exc:
            raise ParserError(f"JSON inválido en {path.name}: {exc}") from exc

        lineas = list(self._flatten(datos))
        return SourceDocument(
            title=path.stem,
            text="\n".join(lineas),
            provenance=provenance_for_path(path),
            media_type=self.media_type,
            metadata={"filename": path.name, "keys": len(lineas)},
        )

    @classmethod
    def _flatten(cls, valor, prefijo: str = ""):
        if isinstance(valor, dict):
            for clave, sub in valor.items():
                yield from cls._flatten(sub, f"{prefijo}.{clave}" if prefijo else str(clave))
        elif isinstance(valor, list):
            for i, sub in enumerate(valor):
                yield from cls._flatten(sub, f"{prefijo}[{i}]")
        else:
            yield f"{prefijo}: {valor}"


class CsvParser(DocumentParser):
    """CSV/TSV: cada fila se emite como `columna: valor`.

    Igual que en JSON, el objetivo es que el texto indexado se parezca a una
    pregunta en lenguaje natural y no a un volcado de datos."""

    media_type = "text/csv"
    SUFFIXES = {".csv", ".tsv"}
    MAX_ROWS = 5000

    def supports(self, path: Path) -> bool:
        return path.suffix.lower() in self.SUFFIXES

    def parse(self, path: Path) -> SourceDocument:
        crudo = self._read_text(path)
        delimitador = "\t" if path.suffix.lower() == ".tsv" else ","
        lector = csv.DictReader(io.StringIO(crudo), delimiter=delimitador)

        filas: list[str] = []
        truncado = False
        for i, fila in enumerate(lector):
            if i >= self.MAX_ROWS:
                truncado = True
                break
            partes = [f"{k}: {v}" for k, v in fila.items() if k and v]
            if partes:
                filas.append(" · ".join(partes))

        if truncado:
            log.warning(
                "[Parser] %s tiene más de %d filas — se indexaron las primeras.",
                path.name, self.MAX_ROWS,
            )

        return SourceDocument(
            title=path.stem,
            text="\n".join(filas),
            provenance=provenance_for_path(path),
            media_type=self.media_type,
            metadata={
                "filename": path.name,
                "rows": len(filas),
                "columns": list(lector.fieldnames or []),
                "truncated": truncado,
            },
        )


class CodeParser(DocumentParser):
    """Código fuente. Las definiciones de nivel superior (`def`, `class`,
    `function`, `struct`…) se detectan como secciones, para que una cita
    pueda decir "runtime.py › class AgentRuntime"."""

    media_type = "text/x-source"
    _DEFINITION = re.compile(
        r"^(?:\s*)(?:async\s+)?(?:def|class|function|func|struct|interface|type)\s+([A-Za-z_][\w]*)",
        re.MULTILINE,
    )

    def supports(self, path: Path) -> bool:
        return path.suffix.lower() in _CODE_SUFFIXES

    def parse(self, path: Path) -> SourceDocument:
        texto = self._read_text(path)
        matches = list(self._DEFINITION.finditer(texto))
        secciones = tuple(
            DocumentSection(
                title=m.group(1),
                body=texto[m.start(): (matches[i + 1].start() if i + 1 < len(matches) else len(texto))],
                level=1,
                start=m.start(),
            )
            for i, m in enumerate(matches)
        )
        return SourceDocument(
            title=path.name,
            text=texto,
            provenance=provenance_for_path(path),
            media_type=_CODE_SUFFIXES.get(path.suffix.lower(), self.media_type),
            sections=secciones,
            metadata={
                "filename": path.name,
                "language": path.suffix.lstrip("."),
                "definitions": [m.group(1) for m in matches],
            },
        )


class PdfParser(DocumentParser):
    """PDF vía `pypdf`. Cada página es una sección.

    Si `pypdf` no está instalado, lanza `MissingDependencyError` con el
    comando exacto. Si el PDF es escaneado (solo imágenes), el texto sale
    vacío y **se dice**: un PDF escaneado necesita OCR, y devolverlo como
    documento vacío lo indexaría como si no tuviera contenido."""

    media_type = "application/pdf"

    def supports(self, path: Path) -> bool:
        return path.suffix.lower() == ".pdf"

    def parse(self, path: Path) -> SourceDocument:
        try:
            from pypdf import PdfReader
        except ImportError as exc:
            raise MissingDependencyError("PDF", "pypdf") from exc

        try:
            lector = PdfReader(str(path))
            paginas = [(i, (pagina.extract_text() or "").strip()) for i, pagina in enumerate(lector.pages)]
        except Exception as exc:  # noqa: BLE001 — pypdf lanza de todo con PDFs corruptos
            raise ParserError(f"No se pudo leer el PDF {path.name}: {exc}") from exc

        con_texto = [(i, t) for i, t in paginas if t]
        if not con_texto:
            raise ParserError(
                f"{path.name} no tiene texto extraíble ({len(paginas)} páginas). "
                "Probablemente sea un PDF escaneado y necesite OCR."
            )

        partes: list[str] = []
        secciones: list[DocumentSection] = []
        offset = 0
        for numero, texto in con_texto:
            encabezado = f"Página {numero + 1}"
            secciones.append(DocumentSection(title=encabezado, body=texto, level=1, start=offset))
            bloque = f"{texto}\n\n"
            partes.append(bloque)
            offset += len(bloque)

        return SourceDocument(
            title=path.stem,
            text="".join(partes).strip(),
            provenance=provenance_for_path(path),
            media_type=self.media_type,
            sections=tuple(secciones),
            metadata={"filename": path.name, "pages": len(paginas), "pages_with_text": len(con_texto)},
        )


class DocxParser(DocumentParser):
    """DOCX vía `python-docx`. Los párrafos con estilo `Heading N` se
    detectan como secciones."""

    media_type = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"

    def supports(self, path: Path) -> bool:
        return path.suffix.lower() == ".docx"

    def parse(self, path: Path) -> SourceDocument:
        try:
            import docx  # type: ignore[import-not-found]
        except ImportError as exc:
            raise MissingDependencyError("DOCX", "python-docx") from exc

        try:
            documento = docx.Document(str(path))
        except Exception as exc:  # noqa: BLE001
            raise ParserError(f"No se pudo leer el DOCX {path.name}: {exc}") from exc

        lineas: list[str] = []
        secciones: list[DocumentSection] = []
        offset = 0
        for parrafo in documento.paragraphs:
            texto = parrafo.text.strip()
            if not texto:
                continue
            estilo = (parrafo.style.name or "") if parrafo.style is not None else ""
            if estilo.startswith("Heading"):
                nivel = int(estilo.split()[-1]) if estilo.split()[-1].isdigit() else 1
                secciones.append(DocumentSection(title=texto, body="", level=nivel, start=offset))
            lineas.append(texto)
            offset += len(texto) + 1

        # Las tablas también son contenido: ignorarlas pierde justo lo que
        # suele importar de un documento técnico.
        for tabla in documento.tables:
            for fila in tabla.rows:
                celdas = [c.text.strip() for c in fila.cells if c.text.strip()]
                if celdas:
                    lineas.append(" · ".join(celdas))

        return SourceDocument(
            title=path.stem,
            text="\n".join(lineas),
            provenance=provenance_for_path(path),
            media_type=self.media_type,
            sections=tuple(secciones),
            metadata={"filename": path.name, "paragraphs": len(lineas), "tables": len(documento.tables)},
        )


class XlsxParser(DocumentParser):
    """XLSX vía `openpyxl`. Cada hoja es una sección; cada fila se emite como
    `columna: valor` usando la primera fila como encabezado."""

    media_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    MAX_ROWS_PER_SHEET = 2000

    def supports(self, path: Path) -> bool:
        return path.suffix.lower() in {".xlsx", ".xlsm"}

    def parse(self, path: Path) -> SourceDocument:
        try:
            from openpyxl import load_workbook  # type: ignore[import-not-found]
        except ImportError as exc:
            raise MissingDependencyError("XLSX", "openpyxl") from exc

        try:
            libro = load_workbook(str(path), read_only=True, data_only=True)
        except Exception as exc:  # noqa: BLE001
            raise ParserError(f"No se pudo leer el XLSX {path.name}: {exc}") from exc

        partes: list[str] = []
        secciones: list[DocumentSection] = []
        offset = 0
        for hoja in libro.worksheets:
            filas = hoja.iter_rows(values_only=True)
            encabezados: list[str] = []
            lineas_hoja: list[str] = []
            for i, fila in enumerate(filas):
                if i >= self.MAX_ROWS_PER_SHEET:
                    break
                valores = ["" if v is None else str(v).strip() for v in fila]
                if not any(valores):
                    continue
                if not encabezados:
                    encabezados = valores
                    continue
                pares = [f"{h}: {v}" for h, v in zip(encabezados, valores) if h and v]
                if pares:
                    lineas_hoja.append(" · ".join(pares))

            if not lineas_hoja:
                continue
            cuerpo = "\n".join(lineas_hoja)
            secciones.append(DocumentSection(title=hoja.title, body=cuerpo, level=1, start=offset))
            bloque = f"{cuerpo}\n\n"
            partes.append(bloque)
            offset += len(bloque)

        libro.close()
        return SourceDocument(
            title=path.stem,
            text="".join(partes).strip(),
            provenance=provenance_for_path(path),
            media_type=self.media_type,
            sections=tuple(secciones),
            metadata={"filename": path.name, "sheets": [s.title for s in secciones]},
        )


#: Orden de consulta. `CodeParser` va último entre los nativos porque su
#: conjunto de extensiones es el más amplio y no debe robarle un `.html`
#: a un parser más específico si algún día se agrega uno.
DEFAULT_PARSERS: tuple[DocumentParser, ...] = (
    MarkdownParser(),
    JsonParser(),
    CsvParser(),
    TextParser(),
    PdfParser(),
    DocxParser(),
    XlsxParser(),
    CodeParser(),
)


class ParserRegistry:
    """Elige el parser adecuado para cada archivo."""

    def __init__(self, parsers: tuple[DocumentParser, ...] = DEFAULT_PARSERS) -> None:
        self._parsers = parsers

    def parser_for(self, path: Path) -> DocumentParser | None:
        return next((p for p in self._parsers if p.supports(path)), None)

    def supported_suffixes(self) -> list[str]:
        sufijos: set[str] = set()
        for parser in self._parsers:
            sufijos.update(getattr(parser, "SUFFIXES", set()))
        sufijos.update(_CODE_SUFFIXES)
        sufijos.update({".pdf", ".docx", ".xlsx", ".xlsm"})
        return sorted(sufijos)

    def parse(self, path: Path, *, max_bytes: int = MAX_FILE_BYTES) -> SourceDocument:
        """Parsea un archivo. Lanza `ParserError` si no se puede — nunca
        devuelve un documento vacío haciendo de cuenta que se pudo leer."""
        if not path.exists():
            raise ParserError(f"No existe el archivo: {path}")
        if not path.is_file():
            raise ParserError(f"No es un archivo: {path}")

        tamano = path.stat().st_size
        if tamano > max_bytes:
            raise ParserError(
                f"{path.name} pesa {tamano / 1_048_576:.1f} MB y el límite es "
                f"{max_bytes / 1_048_576:.0f} MB."
            )

        parser = self.parser_for(path)
        if parser is None:
            raise ParserError(
                f"No hay parser para '{path.suffix or path.name}'. "
                f"Formatos soportados: {', '.join(self.supported_suffixes())}"
            )

        documento = parser.parse(path)
        if documento.is_empty:
            raise ParserError(f"{path.name} se leyó pero no tiene texto indexable.")
        return documento
