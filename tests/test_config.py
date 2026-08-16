from __future__ import annotations

from app.core.config import load_settings

_ENV_VARS = [
    "LLM_PROVIDER",
    "MODEL",
    "GOOGLE_API_KEY",
    "GROQ_API_KEY",
    "OPENROUTER_API_KEY",
    "ANTHROPIC_API_KEY",
    "OBSIDIAN_VAULT_PATH",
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
    assert settings.debug is False
    assert settings.database_path.is_absolute()
    assert settings.obsidian_vault_path.is_absolute()


def test_env_file_overrides_defaults(tmp_path, monkeypatch):
    for var in _ENV_VARS:
        monkeypatch.delenv(var, raising=False)

    env_file = tmp_path / "custom.env"
    env_file.write_text(
        "LLM_PROVIDER=groq\nMODEL=llama-3.3-70b-versatile\nDEBUG=true\nWAKE_WORD=friday\n"
        "CONFIRM_MEDIUM_RISK=false\nENABLE_BLOCKED_TOOLS=true\nAUTOMATION_CHECK_INTERVAL=10\n"
        "TTS_PROVIDER=local\nTTS_VOICE=es-ES-AlvaroNeural\n",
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
