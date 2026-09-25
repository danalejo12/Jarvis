"""Tests para Fase 6 (Personality) — dials, personas y engine."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

import pytest

from app.personality.dials import (
    Dial,
    all_dials,
    dials_to_prompt,
    get_dial,
    load_dials,
    save_dials,
)
from app.personality.engine import PersonalityEngine
from app.personality.personas import (
    Persona,
    ALL_PERSONAS,
    PERSONA_JARVIS,
    default_persona,
    get_persona,
)


# ---------------------------------------------------------------------------
# Dials
# ---------------------------------------------------------------------------


class TestDials:
    def test_all_dials_exist(self):
        dials = all_dials()
        assert len(dials) == 5
        names = {d.name for d in dials}
        assert "humor" in names
        assert "formalidad" in names
        assert "brevedad" in names
        assert "proactividad" in names
        assert "empatia" in names

    def test_get_dial(self):
        d = get_dial("humor")
        assert d is not None
        assert d.name == "humor"
        assert d.default == 0.4

    def test_get_dial_unknown(self):
        assert get_dial("nonexistent") is None

    def test_dial_clamp(self):
        d = Dial(name="test", label="Test", description="", default=0.5)
        assert d.clamp(-0.5) == 0.0
        assert d.clamp(1.5) == 1.0
        assert d.clamp(0.5) == 0.5

    def test_load_dials_defaults(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            vals = load_dials(Path(tmpdir))
            assert vals["humor"] == 0.4
            assert vals["formalidad"] == 0.6

    def test_save_and_load_dials(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            save_dials(Path(tmpdir), {"humor": 0.8, "formalidad": 0.2})
            vals = load_dials(Path(tmpdir))
            assert vals["humor"] == 0.8
            assert vals["formalidad"] == 0.2
            # Other dials should have defaults
            assert vals["brevedad"] == 0.5

    def test_save_dials_clamps_values(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            save_dials(Path(tmpdir), {"humor": 5.0})
            vals = load_dials(Path(tmpdir))
            assert vals["humor"] == 1.0  # clamped

    def test_dials_to_prompt(self):
        prompt = dials_to_prompt({"humor": 0.8, "formalidad": 0.2})
        assert "Humor" in prompt
        assert "alto" in prompt
        assert "Formalidad" in prompt
        assert "bajo" in prompt

    def test_load_dials_corrupt_file(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            (Path(tmpdir) / "jarvis_personality.json").write_text("not json")
            vals = load_dials(Path(tmpdir))
            # Should fall back to defaults
            assert vals["humor"] == 0.4


# ---------------------------------------------------------------------------
# Personas
# ---------------------------------------------------------------------------


class TestPersonas:
    def test_all_personas(self):
        personas = ALL_PERSONAS
        assert len(personas) == 4

    def test_default_persona(self):
        p = default_persona()
        assert p.name == "jarvis"

    def test_get_persona(self):
        p = get_persona("tars")
        assert p is not None
        assert p.label == "TARS (Humor ajustable)"

    def test_get_persona_unknown(self):
        assert get_persona("nonexistent") is None

    def test_persona_has_instructions(self):
        for p in ALL_PERSONAS:
            assert len(p.instructions) > 0

    def test_persona_has_default_dials(self):
        p = get_persona("jarvis")
        assert "humor" in p.default_dials


# ---------------------------------------------------------------------------
# PersonalityEngine
# ---------------------------------------------------------------------------


class TestPersonalityEngine:
    @pytest.fixture()
    def tmp_vault(self, tmp_path):
        return tmp_path

    def test_default_persona(self, tmp_vault):
        engine = PersonalityEngine(tmp_vault)
        assert engine.persona.name == "jarvis"

    def test_set_persona(self, tmp_vault):
        engine = PersonalityEngine(tmp_vault)
        assert engine.set_persona("tars")
        assert engine.persona.name == "tars"

    def test_set_persona_unknown(self, tmp_vault):
        engine = PersonalityEngine(tmp_vault)
        assert not engine.set_persona("nonexistent")
        assert engine.persona.name == "jarvis"

    def test_set_dial(self, tmp_vault):
        engine = PersonalityEngine(tmp_vault)
        assert engine.set_dial("humor", 0.9)
        assert engine.get_dial_value("humor") == 0.9

    def test_set_dial_unknown(self, tmp_vault):
        engine = PersonalityEngine(tmp_vault)
        assert not engine.set_dial("nonexistent", 0.5)

    def test_set_dial_clamps(self, tmp_vault):
        engine = PersonalityEngine(tmp_vault)
        engine.set_dial("humor", 5.0)
        assert engine.get_dial_value("humor") == 1.0

    def test_reset_dials(self, tmp_vault):
        engine = PersonalityEngine(tmp_vault)
        engine.set_dial("humor", 0.9)
        engine.reset_dials()
        assert engine.get_dial_value("humor") == PERSONA_JARVIS.default_dials["humor"]

    def test_personality_prompt(self, tmp_vault):
        engine = PersonalityEngine(tmp_vault)
        prompt = engine.personality_prompt()
        assert "Personalidad" in prompt
        assert "Humor" in prompt

    def test_persistence(self, tmp_vault):
        engine1 = PersonalityEngine(tmp_vault)
        engine1.set_dial("humor", 0.99)
        # Create new engine — should load persisted value
        engine2 = PersonalityEngine(tmp_vault)
        assert engine2.get_dial_value("humor") == 0.99

    def test_persona_persistence(self, tmp_vault):
        engine1 = PersonalityEngine(tmp_vault)
        engine1.set_persona("tars")
        engine2 = PersonalityEngine(tmp_vault, persona_name="jarvis")
        # Dials persist from engine1 — set_persona doesn't overwrite existing dials
        # so humor stays at jarvis default (0.4) even though persona is now tars
        assert engine2.get_dial_value("humor") == 0.4


# ---------------------------------------------------------------------------
# handle_command
# ---------------------------------------------------------------------------


class TestPersonalityCommands:
    @pytest.fixture()
    def engine(self, tmp_path):
        return PersonalityEngine(tmp_path)

    def test_command_change_persona(self, engine):
        result = engine.handle_command("cambia a persona tars")
        assert result is not None
        assert "TARS" in result
        assert engine.persona.name == "tars"

    def test_command_set_dial_number(self, engine):
        result = engine.handle_command("pone el humor en 0.8")
        assert result is not None
        assert "0.8" in result
        assert engine.get_dial_value("humor") == 0.8

    def test_command_increase_dial(self, engine):
        result = engine.handle_command("subí el humor")
        assert result is not None
        assert engine.get_dial_value("humor") == 0.5  # 0.4 + 0.1

    def test_command_decrease_dial(self, engine):
        result = engine.handle_command("bajá la formalidad")
        assert result is not None
        assert engine.get_dial_value("formalidad") == 0.5  # 0.6 - 0.1

    def test_command_reset(self, engine):
        engine.set_dial("humor", 0.9)
        result = engine.handle_command("reseteá los dials")
        assert result is not None
        assert "reseteados" in result

    def test_command_show_dials(self, engine):
        result = engine.handle_command("qué dials tenés")
        assert result is not None
        assert "Humor" in result

    def test_command_non_personality(self, engine):
        result = engine.handle_command("abri el browser")
        assert result is None


def test_default_persona_is_friendly_respectful_and_knows_it_has_a_voice():
    # Bug real: JARVIS respondía "no tengo la capacidad de hablar por voz".
    instrucciones = default_persona().instructions

    assert "Amigable" in instrucciones and "Respetuoso" in instrucciones
    assert "Tienes voz" in instrucciones
    assert "Nunca digas que solo puedes comunicarte por texto" in instrucciones
    # Etapa 3 (Second Brain 5.0): mismo patrón de conciencia de canal —
    # JARVIS sabe que tiene WhatsApp y no se niega a usarlo.
    assert "WhatsApp" in instrucciones
