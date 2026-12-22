from __future__ import annotations

import pytest

from app.ai.providers.anthropic_provider import AnthropicProvider
from app.ai.providers.factory import build_all_configured_providers, create_llm_provider, get_api_key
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
        workspace_path=None, documents_allowed_paths=(),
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
        timezone="UTC", automation_run_on_first_check=False,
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


def test_get_api_key_reads_the_right_field_per_provider():
    assert get_api_key(_settings(llm_provider="google", google_api_key="g")) == "g"
    assert get_api_key(_settings(llm_provider="groq", groq_api_key="q")) == "q"
    assert get_api_key(_settings(llm_provider="openrouter", openrouter_api_key="o")) == "o"
    assert get_api_key(_settings(llm_provider="anthropic", anthropic_api_key="a")) == "a"
    assert get_api_key(_settings(llm_provider="openai", openai_api_key="oa")) == "oa"
    assert get_api_key(_settings(llm_provider="nvidia", nvidia_api_key="n")) == "n"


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


def test_create_llm_provider_dispatches_nvidia():
    provider = create_llm_provider(_settings(llm_provider="nvidia", nvidia_api_key="n"))
    assert isinstance(provider, OpenAICompatibleProvider)


def test_create_llm_provider_dispatches_openai():
    provider = create_llm_provider(_settings(llm_provider="openai", openai_api_key="oa"))
    assert isinstance(provider, OpenAICompatibleProvider)
    assert str(provider._client.base_url) == "https://api.openai.com/v1/"


def test_create_llm_provider_raises_for_unknown_provider():
    with pytest.raises(ValueError):
        create_llm_provider(_settings(llm_provider="does-not-exist"))


def test_create_llm_provider_dispatches_ollama():
    from app.ai.providers.ollama_provider import OllamaProvider

    provider = create_llm_provider(_settings(llm_provider="ollama"))
    assert isinstance(provider, OllamaProvider)


def test_get_api_key_returns_placeholder_for_ollama_without_requiring_a_real_key():
    # Ollama corre 100% local y no valida ninguna key — get_api_key() no
    # debe intentar leer un atributo de Settings que no existe para él.
    assert get_api_key(_settings(llm_provider="ollama")) == "ollama"


# --- build_all_configured_providers (Fase 10: ModelRouter) ------------------


def test_build_all_configured_providers_only_includes_providers_with_api_keys():
    settings = _settings(llm_provider="google", google_api_key="g", groq_api_key="", openrouter_api_key="")

    providers = build_all_configured_providers(settings)

    assert set(providers.keys()) == {"google"}


def test_build_all_configured_providers_includes_every_configured_one():
    settings = _settings(
        llm_provider="google",
        google_api_key="g",
        groq_api_key="q",
        openrouter_api_key="o",
        anthropic_api_key="a",
        openai_api_key="oa",
        nvidia_api_key="n",
    )

    providers = build_all_configured_providers(settings)

    assert set(providers.keys()) == {"google", "groq", "openrouter", "anthropic", "openai", "nvidia"}


def test_build_all_configured_providers_returns_empty_dict_without_any_key():
    settings = _settings(llm_provider="google", google_api_key="")

    assert build_all_configured_providers(settings) == {}


def test_build_all_configured_providers_uses_settings_model_only_for_the_primary():
    settings = _settings(
        llm_provider="groq", model="mi-modelo-especial", groq_api_key="q", google_api_key="g"
    )

    providers = build_all_configured_providers(settings)

    assert providers["groq"]._model == "mi-modelo-especial"
    assert providers["google"]._model != "mi-modelo-especial"  # usa su modelo de respaldo, no el del primario


def test_build_all_configured_providers_uses_nvidia_model_setting():
    settings = _settings(llm_provider="google", google_api_key="g", nvidia_api_key="n", nvidia_model="otro/modelo")

    providers = build_all_configured_providers(settings)

    assert providers["nvidia"]._model == "otro/modelo"
    assert providers["nvidia"]._client.base_url is not None  # se construyó con un cliente real


def test_build_all_configured_providers_uses_openai_model_setting():
    settings = _settings(
        llm_provider="google", google_api_key="g", openai_api_key="oa", openai_model="gpt-4.1-mini"
    )

    providers = build_all_configured_providers(settings)

    assert providers["openai"]._model == "gpt-4.1-mini"


def test_build_all_configured_providers_excludes_ollama_when_disabled():
    settings = _settings(llm_provider="google", google_api_key="g", ollama_enabled=False)

    assert "ollama" not in build_all_configured_providers(settings)


def test_build_all_configured_providers_includes_ollama_when_enabled():
    settings = _settings(
        llm_provider="google", google_api_key="g", ollama_enabled=True, ollama_model="mistral:latest"
    )

    providers = build_all_configured_providers(settings)

    assert "ollama" in providers
    assert providers["ollama"]._model == "mistral:latest"
