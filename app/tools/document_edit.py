"""Read documents and edit existing Word/Excel files without recreating them."""
from __future__ import annotations

import asyncio
import hashlib
import os
import re
import tempfile
import uuid
import zipfile
from pathlib import Path
from typing import Any

from app.interfaces.tool import RiskLevel, Tool, ToolResult
from app.knowledge.parsers import ParserRegistry
from app.security.file_policy import FileAccessPolicy
from app.security.secrets import SecretScanner


def _validate_source(path: Path) -> None:
    if not path.is_file() or path.stat().st_size > 20 * 1024 * 1024:
        raise ValueError("Documento inexistente o superior a 20 MB.")
    if path.suffix.lower() in {".docx", ".xlsx"}:
        with zipfile.ZipFile(path) as archive:
            if sum(entry.file_size for entry in archive.infolist()) > 80 * 1024 * 1024:
                raise ValueError("El documento descomprimido supera el límite de 80 MB.")


class ReadDocumentTool(Tool):
    name = "leer_documento"
    description = "Lee texto y secciones reales de PDF, Word, Excel o texto. Devuelve SHA256 para verificar una edición posterior. No interpreta un PDF escaneado sin OCR."
    risk_level = RiskLevel.SAFE
    input_schema = {"type": "object", "properties": {
        "ruta": {"type": "string"}, "max_caracteres": {"type": "integer", "minimum": 100, "maximum": 50000}}, "required": ["ruta"]}

    def __init__(self, policy: FileAccessPolicy) -> None:
        self.policy = policy

    async def execute(self, **kwargs: Any) -> ToolResult:
        try:
            return await asyncio.to_thread(self._read, kwargs)
        except Exception as exc:
            return ToolResult(False, error=f"No se pudo leer el documento: {exc}")

    def _read(self, parameters: dict[str, Any]) -> ToolResult:
        path = self.policy.resolve(str(parameters["ruta"]))
        _validate_source(path)
        limit = int(parameters.get("max_caracteres", 20000))
        if not 100 <= limit <= 50000:
            raise ValueError("Max_caracteres debe estar entre 100 y 50000.")
        document = ParserRegistry().parse(path, max_bytes=20 * 1024 * 1024)
        if SecretScanner().contains_secret(document.text):
            return ToolResult(False, error="El documento contiene secretos y no se enviará al modelo.")
        return ToolResult(True, output={"ruta": str(path), "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                    "texto": document.text[:limit], "truncado": len(document.text) > limit,
                    "secciones": [section.title for section in document.sections]})


def _paragraphs(container: Any):
    yield from container.paragraphs
    for table in container.tables:
        seen: set[Any] = set()
        for row in table.rows:
            for cell in row.cells:
                if cell._tc not in seen:
                    seen.add(cell._tc)
                    yield from _paragraphs(cell)


def _replace_in_runs(paragraph: Any, old: str, new: str) -> int:
    """Replace from the end so run positions remain stable; retain run styles."""
    runs = paragraph.runs
    text = "".join(run.text for run in runs)
    positions = [match.start() for match in re.finditer(re.escape(old), text)]
    for start in reversed(positions):
        end = start + len(old)
        offset = 0
        inserted = False
        for run in runs:
            run_start, run_end = offset, offset + len(run.text)
            offset = run_end
            if run_end <= start or run_start >= end:
                continue
            left = max(0, start - run_start)
            right = min(len(run.text), end - run_start)
            replacement = new if not inserted else ""
            run.text = run.text[:left] + replacement + run.text[right:]
            inserted = True
    return len(positions)


class EditDocumentTool(Tool):
    name = "editar_documento"
    description = "Edita un Word DOCX existente mediante reemplazos exactos o añade párrafos; en Excel XLSX cambia celdas o añade filas de una hoja existente. Conserva estilos ajenos a la edición y crea una copia por defecto. No edita PDFs ni macros."
    risk_level = RiskLevel.MEDIUM
    input_schema = {"type": "object", "properties": {
        "ruta": {"type": "string"}, "destino": {"type": "string"},
        "sha256_esperado": {"type": "string", "description": "Huella devuelta por leer_documento; evita editar una versión distinta."},
        "reemplazos": {"type": "array", "items": {"type": "object", "properties": {
            "buscar": {"type": "string"}, "reemplazar": {"type": "string"}}, "required": ["buscar", "reemplazar"]}},
        "parrafos": {"type": "array", "items": {"type": "string"}},
        "hoja": {"type": "string"},
        "celdas": {"type": "object", "description": "Dirección A1 -> valor (texto, número, booleano, null o fórmula explícita)."},
        "filas": {"type": "array", "items": {"type": "array"}}}, "required": ["ruta"]}

    def __init__(self, policy: FileAccessPolicy) -> None:
        self.policy = policy

    def risk_for(self, parameters: dict[str, Any]) -> RiskLevel:
        if parameters.get("destino"):
            try:
                return RiskLevel.HIGH if self.policy.resolve(str(parameters["destino"])).exists() else RiskLevel.MEDIUM
            except PermissionError:
                return RiskLevel.HIGH
        return RiskLevel.MEDIUM

    async def execute(self, **kwargs: Any) -> ToolResult:
        try:
            return await asyncio.to_thread(self._edit, kwargs)
        except Exception as exc:
            return ToolResult(False, error=f"No se pudo editar el documento: {exc}")

    def _edit(self, parameters: dict[str, Any]) -> ToolResult:
        source = self.policy.resolve(str(parameters["ruta"]))
        _validate_source(source)
        if source.suffix.lower() not in {".docx", ".xlsx"}:
            raise ValueError("La edición admite DOCX y XLSX. Para PDF crea una nueva versión con generar_documento.")
        destination = self.policy.resolve(str(parameters.get("destino") or source.with_name(f"{source.stem}-editado-{uuid.uuid4().hex[:8]}{source.suffix}")))
        if destination.suffix.lower() != source.suffix.lower():
            raise ValueError("El destino debe conservar el formato del original.")
        original_hash = hashlib.sha256(source.read_bytes()).hexdigest()
        if parameters.get("sha256_esperado") and parameters["sha256_esperado"] != original_hash:
            raise ValueError("El documento cambió desde su lectura. Vuelve a leerlo antes de editar.")
        if source.suffix.lower() == ".docx":
            writer, changes = self._word(source, parameters)
        else:
            writer, changes = self._excel(source, parameters)
        destination.parent.mkdir(parents=True, exist_ok=True)
        handle, temporary_name = tempfile.mkstemp(dir=destination.parent, suffix=source.suffix)
        os.close(handle)
        temporary = Path(temporary_name)
        try:
            writer(temporary)
            if hashlib.sha256(source.read_bytes()).hexdigest() != original_hash:
                raise ValueError("El documento cambió durante la edición; no se guardó el resultado.")
            os.replace(temporary, destination)
        finally:
            temporary.unlink(missing_ok=True)
        return ToolResult(True, output={"ruta": str(destination), "cambios": changes,
                    "original_conservado": destination != source,
                    "sha256": hashlib.sha256(destination.read_bytes()).hexdigest()})

    @staticmethod
    def _word(source: Path, parameters: dict[str, Any]):
        from docx import Document
        document = Document(source)
        replacements, additions = parameters.get("reemplazos", []), parameters.get("parrafos", [])
        if not isinstance(replacements, list) or not isinstance(additions, list) or len(replacements) + len(additions) > 200:
            raise ValueError("Reemplazos/párrafos debe ser una lista de hasta 200 cambios.")
        paragraphs = list(_paragraphs(document))
        seen_parts = set()
        for section in document.sections:
            for part in (section.header, section.footer):
                if part.is_linked_to_previous:
                    continue
                if part.part not in seen_parts:
                    seen_parts.add(part.part)
                    paragraphs.extend(_paragraphs(part))
        changes = 0
        for item in replacements:
            if not isinstance(item, dict) or not isinstance(item.get("buscar"), str) or not item["buscar"] or not isinstance(item.get("reemplazar"), str):
                raise ValueError("Cada reemplazo requiere buscar no vacío y reemplazar como texto.")
            matches = sum(_replace_in_runs(p, item["buscar"], item["reemplazar"]) for p in paragraphs)
            if not matches:
                raise ValueError(f"No se encontró el texto a reemplazar: {item['buscar'][:100]}")
            changes += matches
        for paragraph in additions:
            if not isinstance(paragraph, str):
                raise ValueError("Los párrafos deben ser texto.")
            document.add_paragraph(paragraph)
            changes += 1
        if not changes:
            raise ValueError("No se solicitaron cambios.")
        return document.save, changes

    @staticmethod
    def _excel(source: Path, parameters: dict[str, Any]):
        from openpyxl import load_workbook
        from openpyxl.utils.cell import coordinate_to_tuple
        workbook = load_workbook(source, keep_links=True)
        try:
            sheet_name = parameters.get("hoja") or workbook.active.title
            if sheet_name not in workbook.sheetnames:
                raise ValueError("La hoja solicitada no existe.")
            sheet = workbook[sheet_name]
            cells, rows = parameters.get("celdas", {}), parameters.get("filas", [])
            if not isinstance(cells, dict) or not isinstance(rows, list) or len(cells) + len(rows) > 10000:
                raise ValueError("Celdas/filas inválidas o superiores a 10000 cambios.")
            for coordinate, value in cells.items():
                if not re.fullmatch(r"[A-Z]{1,3}[1-9][0-9]{0,6}", coordinate):
                    raise ValueError("Dirección de celda inválida.")
                row, column = coordinate_to_tuple(coordinate)
                if row > 1048576 or column > 16384 or not isinstance(value, (str, int, float, bool, type(None))):
                    raise ValueError("Celda o valor fuera de los límites de Excel.")
                sheet[coordinate] = value
            for row in rows:
                if not isinstance(row, list) or len(row) > 16384 or any(not isinstance(v, (str, int, float, bool, type(None))) for v in row):
                    raise ValueError("Fila inválida.")
                if sheet.max_row >= 1048576:
                    raise ValueError("No caben más filas en la hoja.")
                sheet.append(row)
            if not cells and not rows:
                raise ValueError("No se solicitaron cambios.")
            # load_workbook in normal mode holds no open archive after reading.
            return workbook.save, len(cells) + len(rows)
        except Exception:
            workbook.close()
            raise
