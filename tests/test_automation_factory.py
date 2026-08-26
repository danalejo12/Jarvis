from __future__ import annotations

from app.automation.factory import build_automation_engine
from app.core.config import Settings
from app.memory.vault import ObsidianVault


def _settings(**overrides) -> Settings:
    base = dict(
        llm_provider="google",
        model="gemini-flash-lite-latest",
        google_api_key="",
        groq_api_key="",
        openrouter_api_key="",
        anthropic_api_key="",
        openai_api_key="",
        openai_model="gpt-4o-mini",
        nvidia_api_key="",
        nvidia_model="meta/llama-3.3-70b-instruct",
        nvidia_base_url="https://integrate.api.nvidia.com/v1",
        ollama_enabled=False,
        ollama_model="mistral:latest",
        ollama_base_url="http://localhost:11434/v1",
        ai_cost_mode="free_only",
        obsidian_vault_path=None,
        workspace_path=None,
        documents_allowed_paths=(),
        stt_provider="local",
        tts_provider="local",
        tts_voice="es-MX-JorgeNeural",
        wake_word="jarvis",
        push_to_talk_key="f9",
        stt_model="base",
        stt_language="es",
        confirm_medium_risk=True,
        enable_blocked_tools=False,
        automation_check_interval_seconds=45,
        timezone="UTC",
        automation_run_on_first_check=False,
        debug=False,
        database_path=None,
        log_dir=None,
        log_level="INFO",
        minimize_to_tray=True,
        global_hotkey="<ctrl>+<alt>+j",
        desktop_ipc_port=48765, start_minimized=False,
    )
    base.update(overrides)
    return Settings(**base)


def test_build_automation_engine_wires_settings_through(tmp_path):
    vault = ObsidianVault(tmp_path / "vault")

    engine = build_automation_engine(_settings(), vault, core_factory=lambda: None)

    assert engine._check_interval == 45
    assert engine._run_on_first_check is False


def test_build_automation_engine_passes_run_on_first_check_true(tmp_path):
    vault = ObsidianVault(tmp_path / "vault")

    engine = build_automation_engine(
        _settings(automation_run_on_first_check=True), vault, core_factory=lambda: None
    )

    assert engine._run_on_first_check is True
