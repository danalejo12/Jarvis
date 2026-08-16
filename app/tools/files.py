from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from app.interfaces.tool import RiskLevel, Tool, ToolResult


class ReadFileTool(Tool):
    name = "leer_archivo"
    description = "Lee y devuelve el contenido de un archivo de texto."
    risk_level = RiskLevel.SAFE
    input_schema = {
        "type": "object",
        "properties": {"ruta": {"type": "string", "description": "Ruta del archivo a leer."}},
        "required": ["ruta"],
    }

    async def execute(self, **kwargs: Any) -> ToolResult:
        ruta = Path(kwargs["ruta"]).expanduser()
        if ruta.is_dir():
            # En Windows, abrir un directorio con open() lanza PermissionError
            # (no IsADirectoryError como en POSIX) — se valida antes de leer.
            return ToolResult(success=False, error=f"'{ruta}' es una carpeta, no un archivo.")
        try:
            contenido = await asyncio.to_thread(ruta.read_text, encoding="utf-8")
        except FileNotFoundError:
            return ToolResult(success=False, error=f"No existe el archivo '{ruta}'.")
        except UnicodeDecodeError:
            return ToolResult(success=False, error=f"'{ruta}' no es un archivo de texto legible.")
        return ToolResult(success=True, output=contenido)


class WriteFileTool(Tool):
    name = "escribir_archivo"
    description = "Escribe texto en un archivo, creándolo si no existe o sobrescribiéndolo si sí."
    risk_level = RiskLevel.MEDIUM
    input_schema = {
        "type": "object",
        "properties": {
            "ruta": {"type": "string", "description": "Ruta del archivo a escribir."},
            "contenido": {"type": "string", "description": "Contenido de texto a escribir."},
        },
        "required": ["ruta", "contenido"],
    }

    async def execute(self, **kwargs: Any) -> ToolResult:
        ruta = Path(kwargs["ruta"]).expanduser()
        contenido = kwargs["contenido"]
        try:
            await asyncio.to_thread(self._write, ruta, contenido)
        except OSError as exc:
            return ToolResult(success=False, error=str(exc))
        return ToolResult(success=True, output=f"Se escribieron {len(contenido)} caracteres en '{ruta}'.")

    @staticmethod
    def _write(ruta: Path, contenido: str) -> None:
        ruta.parent.mkdir(parents=True, exist_ok=True)
        ruta.write_text(contenido, encoding="utf-8")


class ListDirectoryTool(Tool):
    name = "listar_carpeta"
    description = "Lista los archivos y subcarpetas dentro de una carpeta."
    risk_level = RiskLevel.SAFE
    input_schema = {
        "type": "object",
        "properties": {"ruta": {"type": "string", "description": "Ruta de la carpeta a listar."}},
        "required": ["ruta"],
    }

    async def execute(self, **kwargs: Any) -> ToolResult:
        ruta = Path(kwargs["ruta"]).expanduser()
        if not ruta.is_dir():
            return ToolResult(success=False, error=f"'{ruta}' no es una carpeta válida.")
        entradas = await asyncio.to_thread(self._list_entries, ruta)
        return ToolResult(success=True, output="\n".join(entradas) if entradas else "(carpeta vacía)")

    @staticmethod
    def _list_entries(ruta: Path) -> list[str]:
        return sorted(p.name + ("/" if p.is_dir() else "") for p in ruta.iterdir())
