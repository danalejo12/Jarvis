from __future__ import annotations

import asyncio
from typing import Any

from app.core.logging_setup import get_logger
from app.interfaces.tool import RiskLevel, Tool
from app.security.audit import AuditLogger
from app.security.confirmation import ConsoleConfirmationProvider

log = get_logger("permissions")

_RISK_LABELS = {
    RiskLevel.MEDIUM: "riesgo medio",
    RiskLevel.HIGH: "riesgo ALTO",
    RiskLevel.BLOCKED: "riesgo BLOQUEADO — control total del sistema",
}

DEFAULT_CONFIRMATION_TIMEOUT_SECONDS = 120.0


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
        *,
        confirmation_timeout_seconds: float = DEFAULT_CONFIRMATION_TIMEOUT_SECONDS,
    ) -> None:
        self._confirmation = confirmation
        self._audit = audit
        self._confirm_medium_risk = confirm_medium_risk
        self._confirmation_timeout_seconds = confirmation_timeout_seconds

    async def authorize(self, tool: Tool, parameters: dict[str, Any] | None = None) -> bool:
        parameters = parameters or {}
        risk_level = tool.risk_for(parameters)
        if risk_level in (RiskLevel.SAFE, RiskLevel.LOW):
            return True
        if risk_level == RiskLevel.MEDIUM and not self._confirm_medium_risk:
            return True

        etiqueta = _RISK_LABELS[risk_level]
        detalles = tool.confirmation_details(parameters)

        # Variante estructurada (Fase 12 Definitiva): si el proveedor de
        # confirmación la implementa (ej. GuiConfirmationProvider), le manda
        # nombre/riesgo/detalles/parámetros por separado en vez de un único
        # string aplanado. Duck typing a propósito: ConsoleConfirmationProvider
        # y AutoDenyConfirmationProvider no la implementan y siguen exactamente
        # el mismo camino que antes, sin ningún cambio.
        confirm_tool = getattr(self._confirmation, "confirm_tool", None)
        if confirm_tool is not None:
            espera = confirm_tool(
                tool_name=tool.name,
                description=tool.description,
                risk_level=risk_level,
                risk_label=etiqueta,
                details=detalles,
                parameters=parameters,
            )
        else:
            espera = self._confirmation.confirm(
                f"JARVIS quiere usar '{tool.name}' ({etiqueta}): {tool.description}\n\n"
                f"Objetivo de la operacion:\n{detalles}"
            )

        # Sin timeout acá, una confirmación sin responder (el usuario nunca
        # clickea Sí/No, o cierra la GUI) colgaba para siempre el turno
        # entero de `core.think()` — nada la cortaba (`send_message` no
        # tiene su propio timeout). Política real: sin respuesta a tiempo =
        # denegar (nunca ejecutar a ciegas una tool de riesgo real). El
        # proveedor de confirmación (`GuiConfirmationProvider`/consola) ya
        # limpia su propio estado pendiente cuando `wait_for` lo cancela.
        try:
            return await asyncio.wait_for(espera, timeout=self._confirmation_timeout_seconds)
        except TimeoutError:
            log.warning(
                "Confirmación para '%s' sin respuesta en %.0fs — se deniega por política de timeout.",
                tool.name, self._confirmation_timeout_seconds,
            )
            return False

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
