from __future__ import annotations

import pytest

from app.core.config import load_settings

_ENV_VARS = [
    "LLM_PROVIDER",
    "MODEL",
    "GOOGLE_API_KEY",
    "GROQ_API_KEY",
    "OPENROUTER_API_KEY",
    "ANTHROPIC_API_KEY",
    "NVIDIA_API_KEY",
    "NVIDIA_MODEL",
    "NVIDIA_BASE_URL",
    "OLLAMA_ENABLED",
    "OLLAMA_MODEL",
    "OLLAMA_BASE_URL",
    "AI_COST_MODE",
    "OBSIDIAN_VAULT_PATH",
    "WORKSPACE_PATH", "DOCUMENTS_ALLOWED", "JARVIS_TIMEZONE", "AUTOMATION_RUN_ON_FIRST_CHECK",
    "STT_PROVIDER",
    "TTS_PROVIDER",
    "TTS_VOICE",
    "WAKE_WORD",
    "PUSH_TO_TALK_KEY",
    "STT_MODEL",
    "STT_LANGUAGE",
    "CONFIRM_MEDIUM_RISK",
    "ENABLE_BLOCKED_TOOLS",
    "AUTOMATION_CHECK_INTERVAL",
    "DEBUG",
    "DATABASE_PATH",
    "LOG_DIR",
    "LOG_LEVEL",
    "MINIMIZE_TO_TRAY",
    "GLOBAL_HOTKEY",
    "FULL_DISK_ACCESS",
    "SERVER_HOST",
    "SERVER_PORT",
    "SERVER_AUTOSTART",
    "WHATSAPP_BRIDGE_PORT",
]


def test_defaults_when_no_env(tmp_path, monkeypatch):
    for var in _ENV_VARS:
        monkeypatch.delenv(var, raising=False)

    settings = load_settings(env_file=tmp_path / "does_not_exist.env")

    assert settings.llm_provider == "google"
    assert settings.model == "gemini-flash-lite-latest"
    assert settings.tts_provider == "edge"
    assert settings.tts_voice == "es-MX-JorgeNeural"
    assert settings.wake_word == "jarvis"
    assert settings.push_to_talk_key == "f9"
    assert settings.stt_model == "base"
    assert settings.stt_language == "es"
    assert settings.confirm_medium_risk is True
    assert settings.enable_blocked_tools is False
    assert settings.automation_check_interval_seconds == 30
    assert settings.automation_run_on_first_check is False
    assert settings.timezone == "UTC"
    assert settings.debug is False
    assert settings.database_path.is_absolute()
    assert settings.obsidian_vault_path.is_absolute()
    assert settings.ollama_enabled is False
    assert settings.ollama_model == "mistral:latest"
    assert settings.ollama_base_url == "http://localhost:11434/v1"
    assert settings.ai_cost_mode == "free_only"
    assert settings.minimize_to_tray is True
    assert settings.global_hotkey == "<ctrl>+<alt>+j"
    assert settings.full_disk_access is False
    assert settings.server_host == "127.0.0.1"
    assert settings.server_port == 8642
    assert settings.server_autostart is True
    assert settings.whatsapp_bridge_port == 8650


def test_env_file_overrides_defaults(tmp_path, monkeypatch):
    for var in _ENV_VARS:
        monkeypatch.delenv(var, raising=False)

    env_file = tmp_path / "custom.env"
    env_file.write_text(
        "LLM_PROVIDER=groq\nMODEL=llama-3.3-70b-versatile\nDEBUG=true\nWAKE_WORD=friday\n"
        "CONFIRM_MEDIUM_RISK=false\nENABLE_BLOCKED_TOOLS=true\nAUTOMATION_CHECK_INTERVAL=10\n"
        "TTS_PROVIDER=local\nTTS_VOICE=es-ES-AlvaroNeural\n"
        "JARVIS_TIMEZONE=America/Bogota\nAUTOMATION_RUN_ON_FIRST_CHECK=true\n"
        "OLLAMA_ENABLED=true\nOLLAMA_MODEL=llama3.2\nOLLAMA_BASE_URL=http://localhost:9999/v1\n"
        "AI_COST_MODE=any\nMINIMIZE_TO_TRAY=false\nGLOBAL_HOTKEY=<ctrl>+<shift>+j\n"
        "FULL_DISK_ACCESS=true\nSERVER_PORT=9999\nSERVER_AUTOSTART=false\nWHATSAPP_BRIDGE_PORT=9998\n",
        encoding="utf-8",
    )

    settings = load_settings(env_file=env_file)

    assert settings.llm_provider == "groq"
    assert settings.model == "llama-3.3-70b-versatile"
    assert settings.debug is True
    assert settings.wake_word == "friday"
    assert settings.confirm_medium_risk is False
    assert settings.enable_blocked_tools is True
    assert settings.automation_check_interval_seconds == 10
    assert settings.tts_provider == "local"
    assert settings.tts_voice == "es-ES-AlvaroNeural"
    assert settings.timezone == "America/Bogota"
    assert settings.automation_run_on_first_check is True
    assert settings.ollama_enabled is True
    assert settings.ollama_model == "llama3.2"
    assert settings.ollama_base_url == "http://localhost:9999/v1"
    assert settings.ai_cost_mode == "any"
    assert settings.minimize_to_tray is False
    assert settings.global_hotkey == "<ctrl>+<shift>+j"
    assert settings.full_disk_access is True
    assert settings.server_port == 9999
    assert settings.server_autostart is False
    assert settings.whatsapp_bridge_port == 9998


def test_llm_provider_ollama_is_accepted(tmp_path, monkeypatch):
    for var in _ENV_VARS:
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("LLM_PROVIDER", "ollama")

    settings = load_settings(env_file=tmp_path / "does_not_exist.env")

    assert settings.llm_provider == "ollama"


def test_invalid_timezone_raises(tmp_path, monkeypatch):
    for var in _ENV_VARS:
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("JARVIS_TIMEZONE", "no es una zona valida")

    with pytest.raises(ValueError):
        load_settings(env_file=tmp_path / "does_not_exist.env")


def test_api_keys_are_never_in_repr(tmp_path, monkeypatch):
    for var in _ENV_VARS:
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("GOOGLE_API_KEY", "super-secret-google-key")
    monkeypatch.setenv("GROQ_API_KEY", "super-secret-groq-key")
    monkeypatch.setenv("OPENROUTER_API_KEY", "super-secret-openrouter-key")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "super-secret-anthropic-key")

    settings = load_settings(env_file=tmp_path / "does_not_exist.env")

    assert settings.google_api_key == "super-secret-google-key"
    assert settings.groq_api_key == "super-secret-groq-key"
    assert settings.openrouter_api_key == "super-secret-openrouter-key"
    assert settings.anthropic_api_key == "super-secret-anthropic-key"
    rendered = repr(settings)
    assert "super-secret-google-key" not in rendered
    assert "super-secret-groq-key" not in rendered
    assert "super-secret-openrouter-key" not in rendered
    assert "super-secret-anthropic-key" not in rendered
