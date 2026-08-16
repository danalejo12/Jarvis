from __future__ import annotations

from app.core.config import Settings
from app.security.factory import build_permission_manager
from app.security.permissions import PermissionManager


def _settings(**overrides) -> Settings:
    base = dict(
        llm_provider="google",
        model="gemini-flash-lite-latest",
        google_api_key="",
        groq_api_key="",
        openrouter_api_key="",
        anthropic_api_key="",
        obsidian_vault_path=None,
        stt_provider="local",
        tts_provider="local",
        tts_voice="es-MX-JorgeNeural",
        wake_word="jarvis",
        push_to_talk_key="f9",
        stt_model="base",
        stt_language="es",
        confirm_medium_risk=True,
        enable_blocked_tools=False,
        automation_check_interval_seconds=30,
        debug=False,
        database_path=None,
        log_dir=None,
        log_level="INFO",
    )
    base.update(overrides)
    return Settings(**base)


def test_build_permission_manager_returns_configured_instance():
    manager = build_permission_manager(_settings(confirm_medium_risk=False))

    assert isinstance(manager, PermissionManager)
    assert manager._confirm_medium_risk is False
