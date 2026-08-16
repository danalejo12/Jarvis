from __future__ import annotations

from datetime import datetime
from typing import Any

import pytest

from app.automation.engine import AutomationEngine
from app.automation.models import Automation
from app.automation.storage import list_automations, save_automation
from app.memory.vault import ObsidianVault


@pytest.fixture
def vault(tmp_path) -> ObsidianVault:
    return ObsidianVault(tmp_path / "vault")


class _FakeCore:
    def __init__(self, response: str = "hecho", raises: bool = False) -> None:
        self.response = response
        self.raises = raises
        self.prompts: list[str] = []

    async def think(self, text: str) -> str:
        self.prompts.append(text)
        if self.raises:
            raise RuntimeError("boom")
        return self.response


def _factory(core: _FakeCore):
    return lambda: core


async def test_check_once_runs_due_automation_and_marks_last_run(vault):
    save_automation(vault, Automation(name="Café", trigger="daily@08:00", prompt="Recuérdame el café."))
    core = _FakeCore(response="Listo, te recordé el café.")
    results: list[tuple[str, str]] = []

    async def on_result(automation: Automation, resultado: str) -> None:
        results.append((automation.name, resultado))

    engine = AutomationEngine(vault, _factory(core), on_result=on_result)
    await engine.check_once(now=datetime(2026, 8, 15, 8, 0))

    assert results == [("Café", "Listo, te recordé el café.")]
    assert core.prompts and "Recuérdame el café." in core.prompts[0]

    guardada = list_automations(vault)[0]
    assert guardada.last_run == datetime(2026, 8, 15, 8, 0).isoformat()


async def test_check_once_skips_disabled_automation(vault):
    save_automation(vault, Automation(name="Café", trigger="daily@08:00", prompt="x", enabled=False))
    core = _FakeCore()
    engine = AutomationEngine(vault, _factory(core))

    await engine.check_once(now=datetime(2026, 8, 15, 8, 0))

    assert core.prompts == []


async def test_check_once_skips_automation_not_due_yet(vault):
    save_automation(vault, Automation(name="Café", trigger="daily@08:00", prompt="x"))
    core = _FakeCore()
    engine = AutomationEngine(vault, _factory(core))

    await engine.check_once(now=datetime(2026, 8, 15, 7, 0))

    assert core.prompts == []


async def test_check_once_ignores_automation_with_invalid_trigger(vault):
    save_automation(vault, Automation(name="Rota", trigger="cuando sea", prompt="x"))
    core = _FakeCore()
    engine = AutomationEngine(vault, _factory(core))

    await engine.check_once(now=datetime(2026, 8, 15, 8, 0))  # no debe lanzar

    assert core.prompts == []


async def test_run_reports_error_result_without_crashing_engine(vault):
    save_automation(vault, Automation(name="Rompible", trigger="daily@08:00", prompt="x"))
    core = _FakeCore(raises=True)
    results: list[tuple[str, str]] = []

    async def on_result(automation: Automation, resultado: str) -> None:
        results.append((automation.name, resultado))

    engine = AutomationEngine(vault, _factory(core), on_result=on_result)
    await engine.check_once(now=datetime(2026, 8, 15, 8, 0))

    assert len(results) == 1
    assert "error" in results[0][1].lower()
    # el fallo no debe impedir que se registre la ejecución (evita reintentos infinitos)
    assert list_automations(vault)[0].last_run is not None


async def test_check_once_without_on_result_does_not_raise(vault):
    save_automation(vault, Automation(name="Café", trigger="daily@08:00", prompt="x"))
    engine = AutomationEngine(vault, _factory(_FakeCore()))

    await engine.check_once(now=datetime(2026, 8, 15, 8, 0))  # no debe lanzar


async def test_check_once_respects_run_on_first_check_false(vault):
    # every:30m recién creado (nunca corrió): con run_on_first_check=False
    # no debe dispararse en el primer chequeo.
    save_automation(vault, Automation(name="Café", trigger="every:30m", prompt="x"))
    core = _FakeCore()
    engine = AutomationEngine(vault, _factory(core), run_on_first_check=False)

    await engine.check_once(now=datetime(2026, 8, 15, 12, 0))

    assert core.prompts == []


async def test_check_once_run_on_first_check_true_is_the_default(vault):
    save_automation(vault, Automation(name="Café", trigger="every:30m", prompt="x"))
    core = _FakeCore()
    engine = AutomationEngine(vault, _factory(core))  # sin pasar run_on_first_check

    await engine.check_once(now=datetime(2026, 8, 15, 12, 0))

    assert core.prompts  # se disparó en el primer chequeo, comportamiento histórico


async def test_check_once_creates_a_fresh_core_per_run(vault):
    save_automation(vault, Automation(name="A", trigger="daily@08:00", prompt="a"))
    save_automation(vault, Automation(name="B", trigger="daily@08:00", prompt="b"))

    created: list[_FakeCore] = []

    def factory() -> _FakeCore:
        core = _FakeCore()
        created.append(core)
        return core

    engine = AutomationEngine(vault, factory)
    await engine.check_once(now=datetime(2026, 8, 15, 8, 0))

    assert len(created) == 2
