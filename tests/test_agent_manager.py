from __future__ import annotations

import asyncio
from typing import Any

import pytest

from app.agents.base import AgentStatus
from app.agents.manager import AgentBusyError, AgentManager
from app.agents.specs import AgentSpec
from app.interfaces.tool import RiskLevel, Tool, ToolResult
from tests.test_agent_registry import (
    _CODING_SPEC,
    _RESEARCH_SPEC,
    _StubAgent,
)


class _FakeTool(Tool):
    def __init__(self, name: str) -> None:
        self.name = name
        self.description = f"tool falsa {name}"
        self.risk_level = RiskLevel.SAFE
        self.input_schema = {"type": "object", "properties": {}}

    async def execute(self, **kwargs: Any) -> ToolResult:
        return ToolResult(success=True, output="ok")


def _manager_pareja() -> tuple[AgentManager, dict[str, _StubAgent]]:
    from app.agents.registry import AgentRegistry

    reg = AgentRegistry()
    stubs: dict[str, _StubAgent] = {
        "coding": _StubAgent(_CODING_SPEC, capabilities=frozenset({"coding", "python"})),
        "research": _StubAgent(_RESEARCH_SPEC, capabilities=frozenset({"research", "memory"})),
    }
    for stub in stubs.values():
        reg.register(stub)
    return AgentManager(reg, default_timeout_seconds=0.5), stubs


async def test_selector_elige_por_solape_lexico() -> None:
    manager, _ = _manager_pareja()
    assert manager.select("escribe un script de código para automatizar").agent_id == "coding"
    assert manager.select("investiga y resume información guardada en memoria").agent_id == "research"


def test_selector_devuelve_none_sin_solape() -> None:
    manager, _ = _manager_pareja()
    assert manager.select("xyzzy qwerty peanut") is None


async def test_execute_delega_en_el_agente_y_registra() -> None:
    manager, stubs = _manager_pareja()
    resultado = await manager.execute("coding", "correr los tests")
    assert resultado.status is AgentStatus.COMPLETED
    assert stubs["coding"].called_with == ["correr los tests"]
    assert resultado.evidence == ("tests/test_x.py",)
    hist = manager.history()
    assert len(hist) == 1
    assert hist[0]["agent_id"] == "coding"
    assert hist[0]["status"] == "completed"
    assert hist[0]["duration_seconds"] >= 0


async def test_execute_rechaza_agente_inexistente() -> None:
    manager, _ = _manager_pareja()
    with pytest.raises(KeyError):
        await manager.execute("fantasma", "tarea")


async def test_execute_concurrente_lanza_busy() -> None:
    manager, stubs = _manager_pareja()
    stubs["coding"]._delay = 2.0  # noqa: SLF001  (stub de test)

    t1 = asyncio.create_task(manager.execute("coding", "primera", timeout_seconds=5))
    await asyncio.sleep(0.05)
    with pytest.raises(AgentBusyError):
        await manager.execute("coding", "segunda")
    t1.cancel()
    await asyncio.sleep(0)


async def test_timeout_externo_cancela_y_devuelve_timeout() -> None:
    manager, stubs = _manager_pareja()
    stubs["coding"]._delay = 5.0  # noqa: SLF001

    rr = await manager.execute("coding", "tarea lenta", timeout_seconds=0.1)
    assert rr.status is AgentStatus.TIMEOUT
    assert "límite" in (rr.error or "")
    assert manager.in_flight() == []


async def test_cancel_manual_interrumpe_la_ejecucion() -> None:
    manager, stubs = _manager_pareja()
    stubs["coding"]._delay = 5.0  # noqa: SLF001

    t = asyncio.create_task(manager.execute("coding", "tarea cancelable", timeout_seconds=30))
    await asyncio.sleep(0.05)
    assert manager.cancel("coding") is True
    r = await t
    assert r.status is AgentStatus.CANCELLED
    assert manager.cancel("coding") is False  # ya no hay nada en vuelo


def test_cancel_sin_ejecucion_devuelve_false() -> None:
    manager, _ = _manager_pareja()
    assert manager.cancel("coding") is False


async def test_permitted_tools_desde_manager() -> None:
    manager, _ = _manager_pareja()
    tools = {"leer_archivo": _FakeTool("leer_archivo"), "gmail_enviar": _FakeTool("gmail_enviar")}
    vista = manager.permitted_tools("coding", tools)
    assert set(vista) == {"leer_archivo"}


async def test_history_acotada_por_limite() -> None:
    manager, _ = _manager_pareja()
    for i in range(3):
        await manager.execute("coding", f"tarea {i}")
    assert len(manager.history(limit=2)) == 2
    assert manager.history()[-1]["agent_id"] == "coding"