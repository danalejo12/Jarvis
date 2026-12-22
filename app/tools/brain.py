from __future__ import annotations

import asyncio
import webbrowser
from typing import Any

from app.interfaces.tool import RiskLevel, Tool, ToolResult
from app.memory.brain import ObsidianBrain


class BrainStatusTool(Tool):
    name = "estado_cerebro"
    description = "Muestra el vault de Obsidian real, sus notas y el panel de fuentes y acciones verificables."
    risk_level = RiskLevel.SAFE
    input_schema = {"type": "object", "properties": {}}

    def __init__(self, brain: ObsidianBrain) -> None:
        self.brain = brain

    async def execute(self, **kwargs: Any) -> ToolResult:
        try:
            return ToolResult(True, output=await asyncio.to_thread(self.brain.refresh))
        except (OSError, ValueError) as exc:
            return ToolResult(False, error=f"No se pudo leer el cerebro: {exc}")


class OpenBrainTool(BrainStatusTool):
    name = "abrir_cerebro"
    description = "Abre en Obsidian el panel del cerebro de JARVIS. Requiere Obsidian instalado."
    risk_level = RiskLevel.LOW

    async def execute(self, **kwargs: Any) -> ToolResult:
        result = await super().execute(**kwargs)
        if not result.success:
            return result
        aviso = ""
        if self.brain.registered_in_obsidian() is False:
            if not await asyncio.to_thread(self.brain.register_in_obsidian):
                return ToolResult(False, error=f"No pude registrar el vault en Obsidian. Abre Obsidian, elige 'Abrir carpeta como vault' y selecciona '{self.brain.root}'. Después abre Sistema/Cerebro/Inicio.md.")
            aviso = " Registré el vault de JARVIS en Obsidian; si Obsidian ya estaba abierto, ciérralo y vuelve a abrirlo para que aparezca."
        opened = await asyncio.to_thread(webbrowser.open, self.brain.vault_uri)
        if opened and aviso:
            return ToolResult(True, output={**result.output, "aviso": aviso.strip()})
        return ToolResult(bool(opened), output=result.output if opened else None,
                          error=None if opened else "No se pudo abrir Obsidian. Abre el vault y Sistema/Cerebro/Inicio.md.")
