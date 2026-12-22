from __future__ import annotations

import asyncio
from typing import Any

import psutil

from app.interfaces.tool import RiskLevel, Tool, ToolResult


class SystemInfoTool(Tool):
    repeatable_observation = True
    name = "info_sistema"
    description = "Devuelve el uso actual de CPU, memoria, disco y batería del sistema."
    risk_level = RiskLevel.SAFE
    input_schema = {"type": "object", "properties": {}}

    async def execute(self, **kwargs: Any) -> ToolResult:
        info = await asyncio.to_thread(self._collect)
        return ToolResult(success=True, output=info)

    @staticmethod
    def _collect() -> str:
        cpu = psutil.cpu_percent(interval=0.5)
        mem = psutil.virtual_memory()
        disk = psutil.disk_usage("C:\\")

        lineas = [
            f"CPU: {cpu:.0f}%",
            f"Memoria: {mem.percent:.0f}% usada "
            f"({mem.used // (1024 ** 3)} GB de {mem.total // (1024 ** 3)} GB)",
            f"Disco C: {disk.percent:.0f}% usado "
            f"({disk.used // (1024 ** 3)} GB de {disk.total // (1024 ** 3)} GB)",
        ]

        bateria = psutil.sensors_battery()
        if bateria is not None:
            estado = "cargando" if bateria.power_plugged else "en batería"
            lineas.append(f"Batería: {bateria.percent:.0f}% ({estado})")

        return "\n".join(lineas)
