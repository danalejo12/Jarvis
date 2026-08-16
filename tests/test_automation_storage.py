from __future__ import annotations

import pytest

from app.automation.models import Automation
from app.automation.storage import list_automations, save_automation
from app.memory.vault import ObsidianVault


@pytest.fixture
def vault(tmp_path) -> ObsidianVault:
    return ObsidianVault(tmp_path / "vault")


def test_save_and_list_round_trip(vault):
    automation = Automation(name="Café matutino", trigger="daily@08:00", prompt="Recuérdame tomar café.")

    save_automation(vault, automation)
    resultado = list_automations(vault)

    assert len(resultado) == 1
    guardada = resultado[0]
    assert guardada.name == "Café matutino"
    assert guardada.trigger == "daily@08:00"
    assert "Recuérdame tomar café." in guardada.prompt
    assert guardada.enabled is True
    assert guardada.last_run is None


def test_save_automation_updates_existing_by_name(vault):
    original = Automation(name="Café", trigger="daily@08:00", prompt="v1")
    save_automation(vault, original)

    actualizada = Automation(
        name="Café", trigger="daily@09:00", prompt="v2", enabled=False, last_run="2026-08-15T09:00:00"
    )
    save_automation(vault, actualizada)

    resultado = list_automations(vault)
    assert len(resultado) == 1
    assert resultado[0].trigger == "daily@09:00"
    assert "v2" in resultado[0].prompt
    assert resultado[0].enabled is False
    assert resultado[0].last_run == "2026-08-15T09:00:00"


def test_list_automations_empty_when_none_saved(vault):
    assert list_automations(vault) == []


def test_multiple_automations_are_independent(vault):
    save_automation(vault, Automation(name="A", trigger="daily@08:00", prompt="a"))
    save_automation(vault, Automation(name="B", trigger="every:30m", prompt="b"))

    nombres = {a.name for a in list_automations(vault)}
    assert nombres == {"A", "B"}
