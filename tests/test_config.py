from __future__ import annotations

from app.core.config import load_settings

_ENV_VARS = [
    "LLM_PROVIDER",
    "MODEL",
    "LLM_API_KEY",
    "OBSIDIAN_VAULT_PATH",
    "STT_PROVIDER",
    "TTS_PROVIDER",
    "WAKE_WORD",
    "DEBUG",
    "DATABASE_PATH",
    "LOG_DIR",
    "LOG_LEVEL",
]


def test_defaults_when_no_env(tmp_path, monkeypatch):
    for var in _ENV_VARS:
        monkeypatch.delenv(var, raising=False)

    settings = load_settings(env_file=tmp_path / "does_not_exist.env")

    assert settings.llm_provider == "anthropic"
    assert settings.model == "claude-sonnet-5"
    assert settings.wake_word == "jarvis"
    assert settings.debug is False
    assert settings.database_path.is_absolute()
    assert settings.obsidian_vault_path.is_absolute()


def test_env_file_overrides_defaults(tmp_path, monkeypatch):
    for var in _ENV_VARS:
        monkeypatch.delenv(var, raising=False)

    env_file = tmp_path / "custom.env"
    env_file.write_text(
        "LLM_PROVIDER=openai\nMODEL=gpt-test\nDEBUG=true\nWAKE_WORD=friday\n",
        encoding="utf-8",
    )

    settings = load_settings(env_file=env_file)

    assert settings.llm_provider == "openai"
    assert settings.model == "gpt-test"
    assert settings.debug is True
    assert settings.wake_word == "friday"


def test_api_key_is_never_in_repr(tmp_path, monkeypatch):
    for var in _ENV_VARS:
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("LLM_API_KEY", "super-secret-key")

    settings = load_settings(env_file=tmp_path / "does_not_exist.env")

    assert settings.llm_api_key == "super-secret-key"
    assert "super-secret-key" not in repr(settings)
