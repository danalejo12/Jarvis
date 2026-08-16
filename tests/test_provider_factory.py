from __future__ import annotations

import pytest

from app.ai.providers.anthropic_provider import AnthropicProvider
from app.ai.providers.factory import create_llm_provider, get_api_key
from app.ai.providers.google_provider import GoogleProvider
from app.ai.providers.openai_compatible_provider import OpenAICompatibleProvider
from app.core.config import Settings


def _settings(**overrides) -> Settings:
    base = dict(
        llm_provider="google",
        model="gemini-2.5-flash",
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


def test_get_api_key_reads_the_right_field_per_provider():
    assert get_api_key(_settings(llm_provider="google", google_api_key="g")) == "g"
    assert get_api_key(_settings(llm_provider="groq", groq_api_key="q")) == "q"
    assert get_api_key(_settings(llm_provider="openrouter", openrouter_api_key="o")) == "o"
    assert get_api_key(_settings(llm_provider="anthropic", anthropic_api_key="a")) == "a"


def test_get_api_key_raises_for_unknown_provider():
    with pytest.raises(ValueError):
        get_api_key(_settings(llm_provider="does-not-exist"))


def test_create_llm_provider_dispatches_google():
    provider = create_llm_provider(_settings(llm_provider="google", google_api_key="g"))
    assert isinstance(provider, GoogleProvider)


def test_create_llm_provider_dispatches_groq():
    provider = create_llm_provider(_settings(llm_provider="groq", groq_api_key="g"))
    assert isinstance(provider, OpenAICompatibleProvider)


def test_create_llm_provider_dispatches_openrouter():
    provider = create_llm_provider(_settings(llm_provider="openrouter", openrouter_api_key="o"))
    assert isinstance(provider, OpenAICompatibleProvider)


def test_create_llm_provider_dispatches_anthropic():
    provider = create_llm_provider(_settings(llm_provider="anthropic", anthropic_api_key="a"))
    assert isinstance(provider, AnthropicProvider)


def test_create_llm_provider_raises_for_unknown_provider():
    with pytest.raises(ValueError):
        create_llm_provider(_settings(llm_provider="does-not-exist"))
