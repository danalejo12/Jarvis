"""Tools de coworking (Etapa 4 — Second Brain 5.0).

JARVIS deja de leer archivos ajenos y empieza a producir los suyos:
- `generar_documento` crea PDF, Word (.docx), Excel (.xlsx) u HTML a partir
  de texto plano que el propio modelo arma (un resumen, un informe, una
  planilla, una página).

  Formato libre de entrada (consistente, no Markdown completo): los párrafos
  se separan por saltos de línea y los títulos de nivel 1/2 con `# `/`## `
  cuando el tipo lo soporta (PDF/HTML/DOCX). Para Excel, `filas` es una
  lista de listas donde la primera fila es el encabezado.

  Escribir archivos ya es una capacidad existente (`escribir_archivo`); esta
  tool agrega el formato binario/listo para imprimir o compartir, con la
  MISMA `FileAccessPolicy` y el mismo `risk_for` de sobrescritura.

- `generar_imagen` crea una imagen PNG con IA vía la API pública de
  Pollinations ([pollinations.ai](https://pollinations.ai)) — sin API key,
  sin cuenta. La imagen se guarda en el workspace (`imagenes/`) o en la
  ruta indicada, dentro de lo permitido por la política de archivos.

  Riesgo MEDIUM por dos razones: sale por red (generar contenido bajo
  prompt controlado por el usuario es de bajo riesgo, pero el modelo puede
  llegar a pedir imágenes libres de derechos sin verificarlo) y escribe en
  disco. Igual que `generar_documento`, sobrescribir un archivo existente
  eleva a HIGH.
"""

from __future__ import annotations

import asyncio
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from fpdf import FPDF
from docx import Document
from openpyxl import Workbook
from openpyxl.styles import Font

from app.interfaces.tool import RiskLevel, Tool, ToolResult
from app.security.file_policy import FileAccessPolicy

#: URL base de la API pública de imágenes de Pollinations. Se puede
#: sobreescribir con la variable `POLLINATIONS_BASE_URL` (el prompt se
#: concatena después de este prefijo y los parámetros de tamaño van en query).
POLLINATIONS_BASE_URL = os.getenv(
    "POLLINATIONS_BASE_URL", "https://image.pollinations.ai/prompt/"
)

_TIPOS = ("pdf", "docx", "xlsx", "html")

#: Carpeta de fuentes del sistema (Windows). Arial TTF embebida da soporte
#: Unicode completo al PDF; las fuentes core de fpdf2 (Helvetica) fallan en
#: `multi_cell` con acentos Latin-1 tras usar negrita (bug conocido del
#: `line_break`). Si no hay fonts del sistema, se cae a Helvetica.
_FONT_DIR = Path(os.environ.get("SystemRoot", "C:\\Windows")) / "Fonts"


def _font_paths() -> tuple[Path, Path] | None:
    """Devuelve (regular, bold) de Arial si existen, o None para usar las
    fuentes core del estándar PDF como fallback."""
    arial = _FONT_DIR / "arial.ttf"
    bold = _FONT_DIR / "arialbd.ttf"
    if arial.exists() and bold.exists():
        return (arial, bold)
    return None


def _latin1(texto: str) -> str:
    """Reduce el texto al rango que soporta la fuente core de PDF (latin-1).

    El PDF se arma con fuentes Helvetica del estándar PDF (sin embebido de
    fuentes Unicode), así que caracteres fuera de iso-8859-1 (emojis, etc.)
    se reemplazan por `?` en lugar de romper el stream del documento.
    """
    return texto.encode("iso-8859-1", errors="replace").decode("iso-8859-1")


def _escribir_pdf(ruta: Path, titulo: str, texto: str) -> None:
    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()
    rutas = _font_paths()
    familia = "Helvetica"
    if rutas is not None:
        # Arial TTF del sistema: Unicode completo sin el bug de core fonts
        # (multi_cell se cae con acentos; se usa cell/write, sin problemas).
        pdf.add_font("Arial", "", str(rutas[0]))
        pdf.add_font("Arial", "B", str(rutas[1]))
        familia = "Arial"
    if titulo:
        pdf.set_font(familia, "B", 18)
        pdf.cell(0, 10, titulo if rutas else _latin1(titulo), new_x="LMARGIN", new_y="NEXT")
        pdf.ln(2)
    pdf.set_title(titulo or "Documento")
    pdf.set_author("JARVIS")
    pdf.set_font(familia, "", 12)
    for parrafo in texto.split("\n"):
        if parrafo.startswith("## "):
            pdf.set_font(familia, "B", 14)
            parrafo = parrafo[3:]
        elif parrafo.startswith("# "):
            pdf.set_font(familia, "B", 16)
            parrafo = parrafo[2:]
        else:
            pdf.set_font(familia, "", 12)
        pdf.write(8, parrafo if rutas else _latin1(parrafo))
        pdf.ln(4)
    ruta.write_bytes(pdf.output())


def _escribir_word(ruta: Path, contenido: str) -> None:
    doc = Document()
    for parrafo in contenido.split("\n"):
        if parrafo.startswith("## "):
            doc.add_heading(parrafo[3:], level=2)
        elif parrafo.startswith("# "):
            doc.add_heading(parrafo[2:], level=1)
        else:
            doc.add_paragraph(parrafo)
    doc.save(ruta)


def _escribir_excel(ruta: Path, filas: list[list[Any]]) -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "Datos"
    for fila in filas:
        if not isinstance(fila, list) or any(not isinstance(value, (str, int, float, bool, type(None))) for value in fila):
            raise ValueError("Cada fila de Excel debe contener texto, números, booleanos o null.")
        ws.append(fila)
    if filas:
        for celda in ws[1]:
            celda.font = Font(bold=True)
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = ws.dimensions
    wb.save(ruta)


def _html_escape(texto: str) -> str:
    return (
        texto.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    )


def _escribir_html(ruta: Path, titulo: str, texto: str) -> None:
    cuerpo: list[str] = []
    for linea in texto.split("\n"):
        limpia = _html_escape(linea)
        if linea.startswith("## "):
            cuerpo.append(f"<h2>{_html_escape(linea[3:])}</h2>")
        elif linea.startswith("# "):
            cuerpo.append(f"<h1>{_html_escape(linea[2:])}</h1>")
        elif not linea.strip():
            cuerpo.append("<p>&nbsp;</p>")
        else:
            cuerpo.append(f"<p>{limpia}</p>")
    titulo_seguro = _html_escape(titulo or "Documento")
    html = (
        "<!doctype html><html lang='es'><head><meta charset='utf-8'>"
        f"<title>{titulo_seguro}</title></head><body>{''.join(cuerpo)}</body></html>"
    )
    ruta.write_text(html, encoding="utf-8")


def _slug(prompt: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", prompt.lower()).strip("_") or "imagen"


def _descargar(url: str) -> bytes:
    with urllib.request.urlopen(url, timeout=60) as respuesta:
        return respuesta.read()


class GenerarDocumentoTool(Tool):
    """Crea un archivo PDF, Word, Excel u HTML desde texto que arma el modelo."""

    name = "generar_documento"
    description = (
        "Crea un archivo de documento desde texto: PDF, Word (docx), Excel (xlsx) "
        "u HTML. Usala cuando el usuario pida un informe, una planilla, una "
        "'carta' PDF o una página web simple. Escribís el contenido como texto "
        "plano (parrafos separados por saltos de linea; títulos con '# ' o '## ') "
        "y para Excel pasás 'filas': una lista de listas (la primera es el "
        "encabezado). Devuelve la ruta del archivo creado."
    )
    risk_level = RiskLevel.MEDIUM
    input_schema = {
        "type": "object",
        "properties": {
            "tipo": {
                "type": "string",
                "enum": list(_TIPOS),
                "description": "Formato del documento: pdf, docx, xlsx o html.",
            },
            "ruta": {
                "type": "string",
                "description": "Ruta del archivo a crear (por ejemplo informes/resumen.pdf).",
            },
            "titulo": {
                "type": "string",
                "description": "Titulo del documento (opcional; en xlsx se ignora).",
            },
            "contenido": {
                "type": "string",
                "description": "Texto del documento (obligatorio salvo para xlsx).",
            },
            "filas": {
                "type": "array",
                "description": "Para tipo=xlsx: lista de filas; la primera es el encabezado.",
            },
        },
        "required": ["tipo", "ruta"],
    }

    def __init__(self, policy: FileAccessPolicy | None = None, workspace: Path | None = None) -> None:
        self._policy = policy or FileAccessPolicy((Path.cwd(),))
        self._workspace = workspace or Path.cwd()

    # --- riesgo -----------------------------------------------------------

    def risk_for(self, parameters: dict[str, Any]) -> RiskLevel:
        try:
            ruta = self._destination(parameters)
        except (KeyError, PermissionError):
            return RiskLevel.HIGH
        return RiskLevel.HIGH if ruta.exists() else self.risk_level

    def _destination(self, parameters: dict[str, Any]) -> Path:
        ruta = self._policy.resolve(str(parameters.get("ruta", "")))
        tipo = str(parameters.get("tipo", "")).lower()
        if tipo in _TIPOS and ruta.suffix.lower() != f".{tipo}":
            ruta = self._policy.resolve(str(ruta.with_suffix(f".{tipo}")))
        return ruta

    def confirmation_details(self, parameters: dict[str, Any]) -> str:
        try:
            ruta = self._destination(parameters)
            operacion = "SOBRESCRIBIR" if ruta.exists() else "CREAR"
        except (KeyError, PermissionError):
            ruta, operacion = parameters.get("ruta", ""), "RUTA NO AUTORIZADA"
        return (
            f"Formato: {parameters.get('tipo', '')}\n"
            f"Archivo: {ruta}\n"
            f"Operacion: {operacion}"
        )

    # --- ejecución ---------------------------------------------------------

    async def execute(self, **kwargs: Any) -> ToolResult:
        tipo = str(kwargs.get("tipo", "")).lower()
        if tipo not in _TIPOS:
            return ToolResult(
                success=False,
                error=f"Tipo '{tipo}' no soportado. Usa uno de: {', '.join(_TIPOS)}.",
            )
        try:
            ruta = self._destination(kwargs)
        except (KeyError, PermissionError) as exc:
            return ToolResult(success=False, error=str(exc))

        titulo = str(kwargs.get("titulo") or "").strip()
        contenido = str(kwargs.get("contenido") or "")
        filas = kwargs.get("filas") or []

        if ruta.suffix.lower() != f".{tipo}":
            ruta = ruta.with_suffix(f".{tipo}")

        if tipo == "xlsx":
            if not filas:
                return ToolResult(
                    success=False,
                    error="Para 'xlsx' hay que pasar 'filas' (lista de filas, la primera es el encabezado).",
                )
            escritor = lambda: _escribir_excel(ruta, filas)
        else:
            if not contenido.strip():
                return ToolResult(
                    success=False,
                    error="Para este tipo hay que pasar 'contenido' (el texto del documento).",
                )
            if tipo == "pdf":
                escritor = lambda: _escribir_pdf(ruta, titulo, contenido)
            elif tipo == "docx":
                escritor = lambda: _escribir_word(ruta, contenido)
            else:
                escritor = lambda: _escribir_html(ruta, titulo, contenido)

        try:
            ruta.parent.mkdir(parents=True, exist_ok=True)
            await asyncio.to_thread(escritor)
        except Exception as exc:  # noqa: BLE001 — se reporta como fallo de la tool
            return ToolResult(success=False, error=f"No se pudo generar el documento: {exc}")
        return ToolResult(
            success=True,
            output=f"Documento {tipo.upper()} generado en '{ruta}' ({ruta.stat().st_size} bytes).",
        )


class GenerarImagenTool(Tool):
    """Crea una imagen PNG con IA vía la API pública de Pollinations."""

    name = "generar_imagen"
    description = (
        "Genera una imagen PNG con IA usando la API publica de Pollinations "
        "(sin API key) a partir de un prompt. Guarda la imagen en el workspace "
        "o en la ruta indicada y devuelve la ruta. Usala cuando el usuario "
        "quiera una ilustracion, un logo, un fondo o cualquier imagen desde cero."
    )
    risk_level = RiskLevel.MEDIUM
    input_schema = {
        "type": "object",
        "properties": {
            "prompt": {
                "type": "string",
                "description": "Descripcion de la imagen a generar.",
            },
            "ruta": {
                "type": "string",
                "description": "Ruta del PNG a crear (opcional; por defecto imagenes/<prompt>.png).",
            },
            "ancho": {
                "type": "integer",
                "description": "Ancho en pixeles (opcional; default 512).",
            },
            "alto": {
                "type": "integer",
                "description": "Alto en pixeles (opcional; default 512).",
            },
        },
        "required": ["prompt"],
    }

    def __init__(
        self,
        policy: FileAccessPolicy | None = None,
        workspace: Path | None = None,
        base_url: str | None = None,
    ) -> None:
        self._policy = policy or FileAccessPolicy((Path.cwd(),))
        self._workspace = workspace or Path.cwd()
        self._base_url = base_url or POLLINATIONS_BASE_URL

    # --- riesgo -----------------------------------------------------------

    def risk_for(self, parameters: dict[str, Any]) -> RiskLevel:
        try:
            ruta = self._policy.resolve(str(parameters.get("ruta", ""))) if parameters.get("ruta") else None
        except (KeyError, PermissionError):
            return RiskLevel.HIGH
        if ruta is None:
            return self.risk_level
        return RiskLevel.HIGH if ruta.exists() else self.risk_level

    def confirmation_details(self, parameters: dict[str, Any]) -> str:
        ruta = parameters.get("ruta") or f"imagenes/{_slug(str(parameters.get('prompt', '')))}.png"
        return f"Prompt: {parameters.get('prompt', '')}\nArchivo: {ruta}"

    # --- ejecución ---------------------------------------------------------

    async def execute(self, **kwargs: Any) -> ToolResult:
        prompt = str(kwargs.get("prompt", "")).strip()
        if not prompt:
            return ToolResult(success=False, error="Hay que pasar un 'prompt' (la descripcion de la imagen).")

        ruta_texto = str(kwargs.get("ruta") or self._workspace / "imagenes" / f"{_slug(prompt)}.png")
        try:
            ruta = self._policy.resolve(ruta_texto)
        except (PermissionError,) as exc:
            return ToolResult(success=False, error=str(exc))
        if ruta.suffix.lower() not in (".png", ".jpg", ".jpeg", ".webp"):
            ruta = ruta.with_suffix(".png")

        ancho = max(1, int(kwargs.get("ancho") or 512))
        alto = max(1, int(kwargs.get("alto") or 512))
        url = (
            f"{self._base_url}{urllib.parse.quote(prompt)}"
            f"?width={ancho}&height={alto}&nologo=true"
        )
        try:
            datos = await asyncio.to_thread(_descargar, url)
        except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, OSError) as exc:
            return ToolResult(success=False, error=f"Error descargando la imagen: {exc}")

        try:
            ruta.parent.mkdir(parents=True, exist_ok=True)
            await asyncio.to_thread(ruta.write_bytes, datos)
        except Exception as exc:  # noqa: BLE001
            return ToolResult(success=False, error=f"No se pudo guardar la imagen: {exc}")
        return ToolResult(
            success=True,
            output=f"Imagen generada en '{ruta}' ({len(datos)} bytes). Prompt: {prompt}",
        )
