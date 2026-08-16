from __future__ import annotations

import asyncio
from typing import Any

import pygetwindow as gw

from app.interfaces.tool import RiskLevel, Tool, ToolResult

_ACTIONS = ("enfocar", "minimizar", "maximizar", "restaurar", "cerrar")


class ListWindowsTool(Tool):
    name = "listar_ventanas"
    description = "Lista los títulos de las ventanas abiertas actualmente en el escritorio."
    risk_level = RiskLevel.SAFE
    input_schema = {"type": "object", "properties": {}}

    async def execute(self, **kwargs: Any) -> ToolResult:
        titulos = await asyncio.to_thread(self._list_titles)
        if not titulos:
            return ToolResult(success=True, output="No hay ventanas abiertas.")
        return ToolResult(success=True, output="\n".join(titulos))

    @staticmethod
    def _list_titles() -> list[str]:
        return [titulo for titulo in gw.getAllTitles() if titulo.strip()]


class WindowActionTool(Tool):
    name = "controlar_ventana"
    description = (
        "Controla una ventana existente buscándola por título (coincidencia "
        "parcial). Acciones disponibles: 'enfocar', 'minimizar', 'maximizar', "
        "'restaurar', 'cerrar'."
    )
    risk_level = RiskLevel.LOW

    def risk_for(self, parameters: dict[str, Any]) -> RiskLevel:
        return RiskLevel.HIGH if parameters.get("accion") == "cerrar" else RiskLevel.LOW

    def confirmation_details(self, parameters: dict[str, Any]) -> str:
        return f"Ventana: {parameters.get('titulo', '')}\nOperacion: {parameters.get('accion', '')}"
    input_schema = {
        "type": "object",
        "properties": {
            "titulo": {"type": "string", "description": "Título completo o parcial de la ventana."},
            "accion": {"type": "string", "enum": list(_ACTIONS)},
        },
        "required": ["titulo", "accion"],
    }

    async def execute(self, **kwargs: Any) -> ToolResult:
        return await asyncio.to_thread(self._run, kwargs["titulo"], kwargs["accion"])

    @staticmethod
    def _run(titulo: str, accion: str) -> ToolResult:
        coincidencias = gw.getWindowsWithTitle(titulo)
        if not coincidencias:
            return ToolResult(success=False, error=f"No se encontró ninguna ventana con título '{titulo}'.")

        ventana = coincidencias[0]
        metodo = {
            "enfocar": ventana.activate,
            "minimizar": ventana.minimize,
            "maximizar": ventana.maximize,
            "restaurar": ventana.restore,
            "cerrar": ventana.close,
        }[accion]
        metodo()
        return ToolResult(success=True, output=f"Se aplicó '{accion}' a la ventana '{ventana.title}'.")
