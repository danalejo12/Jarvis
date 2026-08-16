from __future__ import annotations

import asyncio
import os
from typing import Any

import psutil

from app.interfaces.tool import RiskLevel, Tool, ToolResult


class OpenAppTool(Tool):
    name = "abrir_aplicacion"
    description = (
        "Abre una aplicación de Windows, archivo o URL. Acepta el nombre de "
        "un ejecutable en el PATH (ej. 'notepad'), una ruta completa, o una "
        "URL (ej. 'https://...')."
    )
    risk_level = RiskLevel.LOW
    input_schema = {
        "type": "object",
        "properties": {
            "objetivo": {
                "type": "string",
                "description": "Nombre de ejecutable, ruta de archivo o URL a abrir.",
            }
        },
        "required": ["objetivo"],
    }

    async def execute(self, **kwargs: Any) -> ToolResult:
        objetivo = kwargs["objetivo"]
        try:
            await asyncio.to_thread(os.startfile, objetivo)  # noqa: S606 — acción esperada del tool
        except OSError as exc:
            return ToolResult(success=False, error=str(exc))
        return ToolResult(success=True, output=f"Se abrió '{objetivo}'.")


class CloseAppTool(Tool):
    name = "cerrar_aplicacion"
    description = "Cierra todos los procesos en ejecución cuyo nombre coincida (ej. 'notepad.exe')."
    risk_level = RiskLevel.MEDIUM
    input_schema = {
        "type": "object",
        "properties": {
            "nombre_proceso": {
                "type": "string",
                "description": "Nombre exacto del proceso a cerrar, ej. 'notepad.exe'.",
            }
        },
        "required": ["nombre_proceso"],
    }

    async def execute(self, **kwargs: Any) -> ToolResult:
        nombre = kwargs["nombre_proceso"]
        cerrados = await asyncio.to_thread(self._close_matching, nombre.lower())
        if not cerrados:
            return ToolResult(success=False, error=f"No se encontró ningún proceso llamado '{nombre}'.")
        return ToolResult(success=True, output=f"Se cerraron {len(cerrados)} proceso(s): {', '.join(cerrados)}")

    @staticmethod
    def _close_matching(nombre_lower: str) -> list[str]:
        cerrados: list[str] = []
        for proc in psutil.process_iter(["pid", "name"]):
            proc_name = proc.info.get("name")
            if proc_name and proc_name.lower() == nombre_lower:
                try:
                    proc.terminate()
                    cerrados.append(proc_name)
                except psutil.Error:
                    continue
        return cerrados


class ListRunningAppsTool(Tool):
    name = "listar_aplicaciones"
    description = "Lista los nombres de los procesos/aplicaciones en ejecución actualmente."
    risk_level = RiskLevel.SAFE
    input_schema = {"type": "object", "properties": {}}

    async def execute(self, **kwargs: Any) -> ToolResult:
        nombres = await asyncio.to_thread(self._list_names)
        return ToolResult(success=True, output=", ".join(nombres))

    @staticmethod
    def _list_names() -> list[str]:
        return sorted({p.info["name"] for p in psutil.process_iter(["name"]) if p.info["name"]})
