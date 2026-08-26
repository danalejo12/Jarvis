from __future__ import annotations

from pathlib import Path

import pytest

from app.core.config import Settings
from app.memory.factory import build_knowledge_store, build_memory_engine, build_project_memory
from app.memory.vault import ObsidianVault


def _settings(tmp_path: Path, **overrides) -> Settings:
    base = dict(
        llm_provider="google", model="m", google_api_key="", groq_api_key="",
        openrouter_api_key="", anthropic_api_key="", openai_api_key="",
        openai_model="gpt-4o-mini", nvidia_api_key="", nvidia_model="m", nvidia_base_url="u",
        ollama_enabled=False, ollama_model="m", ollama_base_url="u", ai_cost_mode="free_only",
        obsidian_vault_path=tmp_path / "vault", workspace_path=tmp_path,
        documents_allowed_paths=(), stt_provider="local", tts_provider="local",
        tts_voice="v", wake_word="jarvis", push_to_talk_key="f9", stt_model="base",
        stt_language="es", confirm_medium_risk=True, enable_blocked_tools=False,
        automation_check_interval_seconds=30, timezone="UTC",
        automation_run_on_first_check=False, debug=False,
        database_path=tmp_path / "data" / "jarvis.db", log_dir=tmp_path / "logs",
        log_level="INFO", minimize_to_tray=True, global_hotkey="<ctrl>+<alt>+j",
        desktop_ipc_port=48765, start_minimized=False,
    )
    base.update(overrides)
    return Settings(**base)


@pytest.fixture
def vault(tmp_path) -> ObsidianVault:
    return ObsidianVault(tmp_path / "vault")


def test_los_defaults_nuevos_no_rompen_settings_existentes(tmp_path):
    """`Settings` se construye a mano en varios tests: los campos nuevos
    tienen default y no pueden volverse obligatorios."""
    s = _settings(tmp_path)
    assert s.memory_semantic_enabled is False
    assert s.active_project == ""


def test_build_knowledge_store_crea_la_base_si_no_existe(tmp_path, vault):
    s = _settings(tmp_path)
    assert not s.database_path.exists()
    store = build_knowledge_store(s)
    assert s.database_path.exists()
    assert store.count_nodes() == 0


def test_el_store_queda_operativo_sin_pasar_por_main(tmp_path, vault):
    """Una automatización o una tarea de agente arma su propio core sin
    pasar por `main()`: las tablas del grafo tienen que existir igual."""
    store = build_knowledge_store(_settings(tmp_path))
    assert store.search_text("cualquier cosa") == []


def test_memory_engine_arranca_sin_semantica_por_defecto(tmp_path, vault):
    engine = build_memory_engine(_settings(tmp_path), vault)
    assert engine.semantic_available is False
    assert engine.stats().nodes == 0


def test_semantica_pedida_pero_no_instalada_no_tumba_el_arranque(tmp_path, vault, monkeypatch):
    """Degradar a búsqueda por palabra clave es un modo de operación
    legítimo — pedir embeddings sin tenerlos no puede impedir que JARVIS
    arranque."""
    import app.memory.engine as engine_module

    monkeypatch.setattr(
        engine_module.MemoryEngine, "enable_semantic", lambda self: False
    )
    engine = build_memory_engine(_settings(tmp_path, memory_semantic_enabled=True), vault)
    assert engine.semantic_available is False


def test_project_memory_comparte_la_base_con_el_engine(tmp_path, vault):
    s = _settings(tmp_path)
    engine = build_memory_engine(s, vault)
    proyectos = build_project_memory(s, vault)
    proyectos.ensure_project("JARVIS", "asistente personal")
    assert engine.stats().nodes == 1
