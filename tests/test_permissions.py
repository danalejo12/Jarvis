from __future__ import annotations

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
