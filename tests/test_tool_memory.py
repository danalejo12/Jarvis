from __future__ import annotations

import pytest

from app.memory.vault import ObsidianVault
from app.tools.memory import ListNotesTool, ReadNoteTool, SaveNoteTool, SearchNotesTool


@pytest.fixture
def vault(tmp_path) -> ObsidianVault:
    return ObsidianVault(tmp_path / "vault")


async def test_save_note_tool_writes_to_vault(vault):
    result = await SaveNoteTool(vault).execute(
        categoria="Preferencias", titulo="Café", contenido="Sin azúcar."
    )

    assert result.success is True
    nota = vault.read_note("Preferencias", "Café")
    assert "Sin azúcar." in nota.content


async def test_save_note_tool_reports_invalid_category(vault):
    result = await SaveNoteTool(vault).execute(categoria="NoExiste", titulo="x", contenido="y")

    assert result.success is False


async def test_read_note_tool_returns_content(vault):
    vault.save_note("Ideas", "Idea A", "contenido de la idea")

    result = await ReadNoteTool(vault).execute(categoria="Ideas", titulo="Idea A")

    assert result.success is True
    assert "contenido de la idea" in result.output


async def test_read_note_tool_reports_missing_note(vault):
    result = await ReadNoteTool(vault).execute(categoria="Ideas", titulo="no existe")

    assert result.success is False


async def test_list_notes_tool_lists_category(vault):
    vault.save_note("Tareas", "Tarea 1", "x")

    result = await ListNotesTool(vault).execute(categoria="Tareas")

    assert result.success is True
    assert result.output == "Tareas/Tarea 1"


async def test_list_notes_tool_reports_when_empty(vault):
    result = await ListNotesTool(vault).execute()

    assert result.success is True
    assert "no hay notas" in result.output.lower()


async def test_search_notes_tool_finds_matches(vault):
    vault.save_note("Preferencias", "Café", "Sin azúcar, con leche de avena.")

    result = await SearchNotesTool(vault).execute(texto="avena")

    assert result.success is True
    assert "Café" in result.output


async def test_search_notes_tool_reports_no_matches(vault):
    result = await SearchNotesTool(vault).execute(texto="algo que no existe")

    assert result.success is True
    assert "no se encontraron" in result.output.lower()
