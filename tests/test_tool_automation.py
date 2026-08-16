from __future__ import annotations

import pytest

from app.automation.models import Automation
from app.automation.storage import list_automations, save_automation
from app.memory.vault import ObsidianVault
from app.tools.automation import CreateAutomationTool, ListAutomationsTool, ToggleAutomationTool


@pytest.fixture
def vault(tmp_path) -> ObsidianVault:
    return ObsidianVault(tmp_path / "vault")


async def test_create_automation_tool_saves_it(vault):
    result = await CreateAutomationTool(vault).execute(
        nombre="Café", trigger="daily@08:00", prompt="Recuérdame el café."
    )

    assert result.success is True
    guardadas = list_automations(vault)
    assert len(guardadas) == 1
    assert guardadas[0].trigger == "daily@08:00"


async def test_create_automation_tool_rejects_invalid_trigger(vault):
    result = await CreateAutomationTool(vault).execute(
        nombre="Rota", trigger="cuando sea", prompt="x"
    )

    assert result.success is False
    assert list_automations(vault) == []


async def test_list_automations_tool_reports_empty(vault):
    result = await ListAutomationsTool(vault).execute()

    assert result.success is True
    assert "no hay automatizaciones" in result.output.lower()


async def test_list_automations_tool_shows_details(vault):
    save_automation(vault, Automation(name="Café", trigger="daily@08:00", prompt="x"))

    result = await ListAutomationsTool(vault).execute()

    assert "Café" in result.output
    assert "daily@08:00" in result.output
    assert "habilitada" in result.output


async def test_toggle_automation_tool_disables_and_enables(vault):
    save_automation(vault, Automation(name="Café", trigger="daily@08:00", prompt="x"))
    tool = ToggleAutomationTool(vault)

    off_result = await tool.execute(nombre="Café", habilitada=False)
    assert off_result.success is True
    assert list_automations(vault)[0].enabled is False

    on_result = await tool.execute(nombre="Café", habilitada=True)
    assert on_result.success is True
    assert list_automations(vault)[0].enabled is True


async def test_toggle_automation_tool_reports_unknown_name(vault):
    result = await ToggleAutomationTool(vault).execute(nombre="no existe", habilitada=True)

    assert result.success is False
