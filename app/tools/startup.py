from __future__ import annotations

from typing import Any

from app.core.startup_service import StartupService
from app.interfaces.tool import RiskLevel, Tool, ToolResult

_OPERATIONS = ("activar", "desactivar", "estado")


class StartupControlTool(Tool):
    """Único camino real por el que una instrucción en lenguaje natural
    ("Inicia con Windows.") puede llegar al registro real
    (`Intent → Router → AgentRuntime/JarvisCore → ToolRouter → esta tool →
    StartupService → WindowsStartupProvider → registro real → verify`).
    Antes de esta tool, "inicio con Windows" solo existía como toggle de
    GUI — no había ningún camino de voz/chat hacia `StartupService`."""

    name = "configurar_inicio_automatico"
    description = (
        "Activa, desactiva o consulta si JARVIS inicia automáticamente con Windows. "
        "Cada cambio se verifica releyendo el registro real después de escribirlo — "
        "nunca asume éxito."
    )
    risk_level = RiskLevel.SAFE
    input_schema = {
        "type": "object",
        "properties": {"operacion": {"type": "string", "enum": list(_OPERATIONS)}},
        "required": ["operacion"],
    }

    def __init__(self, service: StartupService | None = None) -> None:
        self._service = service or StartupService()

    def risk_for(self, parameters: dict[str, Any]) -> RiskLevel:
        # "estado" es de solo lectura; activar/desactivar modifican el
        # registro real del sistema operativo — mismo criterio que
        # cualquier otra tool que muta estado persistente (MEDIUM, pide
        # confirmación real).
        return RiskLevel.SAFE if parameters.get("operacion") == "estado" else RiskLevel.MEDIUM

    def confirmation_details(self, parameters: dict[str, Any]) -> str:
        return f"Inicio automático con Windows: {parameters.get('operacion', '?')}."

    async def execute(self, **kwargs: Any) -> ToolResult:
        operacion = kwargs.get("operacion")
        if operacion == "estado":
            habilitado = self._service.is_startup_enabled()
            return ToolResult(
                success=True,
                output=f"Inicio automático con Windows: {'activado' if habilitado else 'desactivado'} (verificado en el registro real).",
            )
        if operacion == "activar":
            resultado = self._service.enable_startup()
        elif operacion == "desactivar":
            resultado = self._service.disable_startup()
        else:
            return ToolResult(success=False, error=f"Operación desconocida: {operacion!r}.")

        if not resultado.success:
            return ToolResult(success=False, error=resultado.message)
        return ToolResult(success=True, output=resultado.message)
