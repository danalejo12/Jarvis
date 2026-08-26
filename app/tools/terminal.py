from __future__ import annotations

from pathlib import Path
from typing import Any

from app.interfaces.tool import RiskLevel, Tool, ToolResult
from app.tools.process_utils import run_subprocess

DEFAULT_TIMEOUT_SECONDS = 30


class RunCommandTool(Tool):
    """Ejecuta comandos de PowerShell — acceso total al sistema.

    `risk_level = BLOCKED`: por diseño (ver `RiskLevel` en
    `app/interfaces/tool.py`), `app/tools/registry.py` excluye esta tool del
    registro activo mientras no exista un `PermissionManager` (Fase 5) capaz
    de pedir confirmación antes de ejecutarla.
    """

    name = "ejecutar_comando"
    description = "Ejecuta un comando de PowerShell y devuelve su salida (stdout/stderr)."
    risk_level = RiskLevel.BLOCKED
    input_schema = {
        "type": "object",
        "properties": {
            "comando": {"type": "string", "description": "Comando de PowerShell a ejecutar."}
        },
        "required": ["comando"],
    }

    def __init__(self, timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS) -> None:
        self._timeout_seconds = timeout_seconds

    def confirmation_details(self, parameters: dict[str, Any]) -> str:
        return (
            "Programa: powershell.exe\n"
            f"Comando: {parameters.get('comando', '')}\n"
            f"Directorio: {Path.cwd()}\nRiesgo: BLOQUEADO"
        )

    async def execute(self, **kwargs: Any) -> ToolResult:
        comando = kwargs["comando"]
        # Fase F: la ejecución real (timeout + cancelación matando el
        # proceso real, nunca huérfano) vive en app.tools.process_utils,
        # compartida con GitTool/TestRunnerTool — mismo comportamiento que
        # antes, ya no duplicado acá.
        resultado = await run_subprocess(
            "powershell", "-NoProfile", "-NonInteractive", "-Command", comando,
            timeout_seconds=self._timeout_seconds,
        )
        if resultado.timed_out:
            return ToolResult(
                success=False, error=f"El comando superó el timeout de {self._timeout_seconds}s."
            )

        salida = resultado.stdout.strip()
        error = resultado.stderr.strip()
        if resultado.returncode != 0:
            return ToolResult(success=False, error=error or f"Código de salida {resultado.returncode}")
        return ToolResult(success=True, output=salida or "(sin salida)")
