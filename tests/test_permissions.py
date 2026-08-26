from __future__ import annotations

import asyncio
from typing import Any

import pytest

from app.interfaces.tool import RiskLevel, Tool, ToolResult
from app.security.permissions import PermissionManager


class _StubTool(Tool):
    def __init__(self, name: str, risk_level: RiskLevel) -> None:
        self.name = name
        self.description = f"Tool de prueba con riesgo {risk_level.name}"
        self.risk_level = risk_level
        self.input_schema = {"type": "object", "properties": {}}

    async def execute(self, **kwargs: Any) -> ToolResult:
        return ToolResult(success=True, output="ok")


class _FakeConfirmation:
    def __init__(self, answer: bool) -> None:
        self.answer = answer
        self.messages: list[str] = []

    async def confirm(self, message: str) -> bool:
        self.messages.append(message)
        return self.answer


class _FakeAudit:
    def __init__(self) -> None:
        self.records: list[dict] = []

    def record(self, **kwargs: Any) -> None:
        self.records.append(kwargs)


@pytest.mark.parametrize("risk", [RiskLevel.SAFE, RiskLevel.LOW])
async def test_safe_and_low_risk_never_ask_for_confirmation(risk):
    confirmation = _FakeConfirmation(answer=False)  # si preguntara, negaría
    manager = PermissionManager(confirmation, _FakeAudit())

    autorizado = await manager.authorize(_StubTool("tool", risk))

    assert autorizado is True
    assert confirmation.messages == []


async def test_medium_risk_asks_when_confirm_medium_risk_is_true():
    confirmation = _FakeConfirmation(answer=True)
    manager = PermissionManager(confirmation, _FakeAudit(), confirm_medium_risk=True)

    autorizado = await manager.authorize(_StubTool("escribir_archivo", RiskLevel.MEDIUM))

    assert autorizado is True
    assert len(confirmation.messages) == 1


async def test_medium_risk_skips_confirmation_when_disabled():
    confirmation = _FakeConfirmation(answer=False)
    manager = PermissionManager(confirmation, _FakeAudit(), confirm_medium_risk=False)

    autorizado = await manager.authorize(_StubTool("escribir_archivo", RiskLevel.MEDIUM))

    assert autorizado is True
    assert confirmation.messages == []


async def test_high_risk_always_asks_regardless_of_config():
    confirmation = _FakeConfirmation(answer=False)
    manager = PermissionManager(confirmation, _FakeAudit(), confirm_medium_risk=False)

    autorizado = await manager.authorize(_StubTool("cerrar_aplicacion", RiskLevel.HIGH))

    assert autorizado is False
    assert len(confirmation.messages) == 1


async def test_blocked_risk_always_asks_with_strong_wording():
    confirmation = _FakeConfirmation(answer=True)
    manager = PermissionManager(confirmation, _FakeAudit())

    autorizado = await manager.authorize(_StubTool("ejecutar_comando", RiskLevel.BLOCKED))

    assert autorizado is True
    assert "BLOQUEADO" in confirmation.messages[0]


class _FakeStructuredConfirmation:
    """Simula un proveedor que SÍ implementa confirm_tool (ej.
    GuiConfirmationProvider, Fase 12 Definitiva) — no implementa confirm()
    en absoluto, para probar que PermissionManager nunca lo necesita cuando
    confirm_tool está disponible."""

    def __init__(self, answer: bool) -> None:
        self.answer = answer
        self.calls: list[dict] = []

    async def confirm_tool(self, **kwargs: Any) -> bool:
        self.calls.append(kwargs)
        return self.answer


async def test_authorize_uses_confirm_tool_when_available_with_structured_fields():
    confirmation = _FakeStructuredConfirmation(answer=True)
    manager = PermissionManager(confirmation, _FakeAudit())
    tool = _StubTool("escribir_archivo", RiskLevel.MEDIUM)

    autorizado = await manager.authorize(tool, {"ruta": "x.txt"})

    assert autorizado is True
    assert len(confirmation.calls) == 1
    llamada = confirmation.calls[0]
    assert llamada["tool_name"] == "escribir_archivo"
    assert llamada["risk_level"] == RiskLevel.MEDIUM
    assert llamada["parameters"] == {"ruta": "x.txt"}
    assert "riesgo medio" in llamada["risk_label"]
    assert llamada["details"]  # tool.confirmation_details() no vacío


async def test_authorize_falls_back_to_flattened_confirm_when_confirm_tool_absent():
    # Regresión: ConsoleConfirmationProvider/AutoDenyConfirmationProvider no
    # implementan confirm_tool — deben seguir funcionando por el camino
    # flatten-a-un-string de siempre, sin ningún cambio de comportamiento.
    confirmation = _FakeConfirmation(answer=True)
    manager = PermissionManager(confirmation, _FakeAudit())

    autorizado = await manager.authorize(_StubTool("escribir_archivo", RiskLevel.MEDIUM))

    assert autorizado is True
    assert len(confirmation.messages) == 1
    assert "escribir_archivo" in confirmation.messages[0]


# --- Sprint de Reliability: timeout real sobre una confirmación colgada ----
# Antes de este fix, `authorize()` esperaba `confirm()`/`confirm_tool()`
# para siempre — si nadie respondía nunca (usuario ausente, GUI cerrada a
# medias), el turno entero de `core.think()` quedaba colgado para siempre
# (ninguna capa por encima tenía su propio timeout). Política real: sin
# respuesta a tiempo, se deniega — nunca se ejecuta a ciegas.


class _NeverRespondingConfirmation:
    def __init__(self) -> None:
        self.cancelled = False

    async def confirm(self, message: str) -> bool:
        try:
            await asyncio.sleep(3600)
        except asyncio.CancelledError:
            self.cancelled = True
            raise
        return True  # nunca se alcanza


class _NeverRespondingStructuredConfirmation:
    def __init__(self) -> None:
        self.cancelled = False

    async def confirm_tool(self, **kwargs: Any) -> bool:
        try:
            await asyncio.sleep(3600)
        except asyncio.CancelledError:
            self.cancelled = True
            raise
        return True  # nunca se alcanza


async def test_unanswered_confirmation_times_out_and_denies():
    confirmation = _NeverRespondingConfirmation()
    manager = PermissionManager(confirmation, _FakeAudit(), confirmation_timeout_seconds=0.05)

    autorizado = await manager.authorize(_StubTool("escribir_archivo", RiskLevel.MEDIUM))

    assert autorizado is False


async def test_unanswered_confirmation_cancels_the_underlying_wait_on_timeout():
    """No solo devuelve False — cancela la espera real en vez de dejarla
    huérfana corriendo para siempre en segundo plano."""
    confirmation = _NeverRespondingConfirmation()
    manager = PermissionManager(confirmation, _FakeAudit(), confirmation_timeout_seconds=0.05)

    await manager.authorize(_StubTool("escribir_archivo", RiskLevel.MEDIUM))
    await asyncio.sleep(0)  # deja correr un tick para que la cancelación se propague

    assert confirmation.cancelled is True


async def test_unanswered_structured_confirmation_also_times_out():
    confirmation = _NeverRespondingStructuredConfirmation()
    manager = PermissionManager(confirmation, _FakeAudit(), confirmation_timeout_seconds=0.05)

    autorizado = await manager.authorize(_StubTool("escribir_archivo", RiskLevel.MEDIUM))

    assert autorizado is False


async def test_confirmation_within_the_timeout_still_succeeds():
    """Regresión: el timeout no debe interferir con una respuesta normal y
    rápida — sigue funcionando exactamente igual que antes."""
    confirmation = _FakeConfirmation(answer=True)
    manager = PermissionManager(confirmation, _FakeAudit(), confirmation_timeout_seconds=5.0)

    autorizado = await manager.authorize(_StubTool("escribir_archivo", RiskLevel.MEDIUM))

    assert autorizado is True


def test_log_delegates_to_audit():
    audit = _FakeAudit()
    manager = PermissionManager(_FakeConfirmation(answer=True), audit)

    manager.log(
        tool_name="leer_archivo",
        risk_level=RiskLevel.SAFE,
        parameters={"ruta": "a.txt"},
        authorized=True,
        result="contenido",
    )

    assert audit.records == [
        {
            "tool_name": "leer_archivo",
            "risk_level": RiskLevel.SAFE,
            "parameters": {"ruta": "a.txt"},
            "authorized": True,
            "result": "contenido",
        }
    ]
