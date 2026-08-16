from __future__ import annotations

from typing import Any

from app.interfaces.tool import RiskLevel, Tool
from app.security.audit import AuditLogger
from app.security.confirmation import ConsoleConfirmationProvider

_RISK_LABELS = {
    RiskLevel.MEDIUM: "riesgo medio",
    RiskLevel.HIGH: "riesgo ALTO",
    RiskLevel.BLOCKED: "riesgo BLOQUEADO — control total del sistema",
}


class PermissionManager:
    """Decide si una tool puede ejecutarse y registra cada intento en el
    audit log.

    Política por `RiskLevel` (ver `app/interfaces/tool.py`):
    - SAFE / LOW: se ejecuta directo, sin pedir confirmación (pero sí se
      audita).
    - MEDIUM: pide confirmación si `confirm_medium_risk` está activo
      (configurable — por defecto sí).
    - HIGH: siempre pide confirmación.
    - BLOCKED: solo llega aquí si el usuario habilitó explícitamente estas
      tools (`ENABLE_BLOCKED_TOOLS=true` en `.env`, ver
      `app/tools/registry.py`); aun así, siempre pide confirmación explícita
      con una advertencia más fuerte.
    """

    def __init__(
        self,
        confirmation: ConsoleConfirmationProvider,
        audit: AuditLogger,
        confirm_medium_risk: bool = True,
    ) -> None:
        self._confirmation = confirmation
        self._audit = audit
        self._confirm_medium_risk = confirm_medium_risk

    async def authorize(self, tool: Tool) -> bool:
        if tool.risk_level in (RiskLevel.SAFE, RiskLevel.LOW):
            return True
        if tool.risk_level == RiskLevel.MEDIUM and not self._confirm_medium_risk:
            return True

        etiqueta = _RISK_LABELS[tool.risk_level]
        return await self._confirmation.confirm(f"JARVIS quiere usar '{tool.name}' ({etiqueta}): {tool.description}")

    def log(
        self, *, tool_name: str, risk_level: RiskLevel, parameters: dict[str, Any], authorized: bool, result: str
    ) -> None:
        self._audit.record(
            tool_name=tool_name,
            risk_level=risk_level,
            parameters=parameters,
            authorized=authorized,
            result=result,
        )
