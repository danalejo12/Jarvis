from __future__ import annotations

import pytest

from app.memory.vault import ObsidianVault, slugify


@pytest.fixture
def vault(tmp_path) -> ObsidianVault:
    return ObsidianVault(tmp_path / "vault")


def test_slugify_preserves_spaces_and_accents_but_strips_invalid_chars():
    assert slugify("Café favorito: el de la esquina?") == "Café favorito el de la esquina"


def test_save_and_read_note_round_trip(vault):
    vault.save_note("Preferencias", "Café", "Le gusta el café sin azúcar.")

    nota = vault.read_note("Preferencias", "Café")

    assert nota is not None
    assert nota.category == "Preferencias"
    assert nota.title == "Café"
    assert "Le gusta el café sin azúcar." in nota.content
    assert nota.metadata["tipo"] == "preferencias"
    assert "creado" in nota.metadata
    assert "actualizado" in nota.metadata


def test_save_note_accepts_extra_metadata(vault):
    # Usado por las automatizaciones (Fase 8) para guardar trigger/habilitada
    # /última ejecución en el frontmatter, sin que ObsidianVault sepa nada de
    # automatizaciones.
    vault.save_note(
        "Automatizaciones",
        "Café",
        "Recuérdame el café.",
        extra_metadata={"trigger": "daily@08:00", "habilitada": True},
    )

    nota = vault.read_note("Automatizaciones", "Café")

    assert nota.metadata["trigger"] == "daily@08:00"
    assert nota.metadata["habilitada"] is True


def test_save_note_extra_metadata_persists_across_updates(vault):
    vault.save_note("Automatizaciones", "Café", "v1", extra_metadata={"trigger": "daily@08:00"})
    vault.save_note("Automatizaciones", "Café", "v2", extra_metadata={"trigger": "daily@09:00"})

    nota = vault.read_note("Automatizaciones", "Café")

    assert nota.metadata["trigger"] == "daily@09:00"
    assert "v2" in nota.content


def test_save_note_rejects_invalid_category(vault):
    with pytest.raises(ValueError):
        vault.save_note("NoExiste", "titulo", "contenido")


def test_save_note_preserves_creation_date_on_update(vault, monkeypatch):
    import app.memory.vault as vault_module
    from datetime import date

    monkeypatch.setattr(vault_module, "date", type("FixedDate", (), {"today": staticmethod(lambda: date(2026, 1, 1))}))
    vault.save_note("Ideas", "Idea 1", "primera versión")

    monkeypatch.setattr(vault_module, "date", type("FixedDate", (), {"today": staticmethod(lambda: date(2026, 6, 1))}))
    vault.save_note("Ideas", "Idea 1", "segunda versión")

    nota = vault.read_note("Ideas", "Idea 1")

    assert nota.metadata["creado"] == "2026-01-01"
    assert nota.metadata["actualizado"] == "2026-06-01"
    assert "segunda versión" in nota.content
    assert "primera versión" not in nota.content


def test_read_note_returns_none_when_missing(vault):
    assert vault.read_note("Ideas", "no existe") is None


def test_list_notes_filters_by_category(vault):
    vault.save_note("Ideas", "Idea A", "a")
    vault.save_note("Ideas", "Idea B", "b")
    vault.save_note("Tareas", "Tarea 1", "t")

    assert vault.list_notes("Ideas") == ["Ideas/Idea A", "Ideas/Idea B"]


def test_list_notes_without_category_lists_everything(vault):
    vault.save_note("Ideas", "Idea A", "a")
    vault.save_note("Tareas", "Tarea 1", "t")

    todas = vault.list_notes()

    assert "Ideas/Idea A" in todas
    assert "Tareas/Tarea 1" in todas


def test_list_notes_returns_empty_when_vault_is_empty(vault):
    assert vault.list_notes() == []


def test_search_notes_matches_title_and_content(vault):
    vault.save_note("Preferencias", "Café", "Sin azúcar, con leche de avena.")
    vault.save_note("Ideas", "Viaje a Japón", "Visitar Kioto en primavera.")

    por_contenido = vault.search_notes("avena")
    por_titulo = vault.search_notes("japón")

    assert [n.title for n in por_contenido] == ["Café"]
    assert [n.title for n in por_titulo] == ["Viaje a Japón"]


def test_search_notes_returns_empty_when_no_match(vault):
    vault.save_note("Ideas", "Idea A", "contenido irrelevante")

    assert vault.search_notes("no existe en ninguna nota") == []


def test_load_user_context_combines_usuario_and_preferencias(vault):
    vault.save_note("Usuario", "Perfil", "Se llama Miguel.")
    vault.save_note("Preferencias", "Café", "Sin azúcar.")
    vault.save_note("Ideas", "Idea irrelevante", "no debería aparecer en el contexto")

    contexto = vault.load_user_context()

    assert "Se llama Miguel." in contexto
    assert "Sin azúcar." in contexto
    assert "no debería aparecer" not in contexto


def test_load_user_context_empty_when_no_notes(vault):
    assert vault.load_user_context() == ""
