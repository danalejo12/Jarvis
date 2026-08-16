from __future__ import annotations

from app.ai.providers.anthropic_provider import AnthropicProvider
from app.ai.providers.google_provider import GoogleProvider
from app.ai.providers.openai_compatible_provider import OpenAICompatibleProvider
from app.core.config import Settings
from app.interfaces.llm_provider import LLMProvider

GROQ_BASE_URL = "https://api.groq.com/openai/v1"
OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"

# Mapea LLM_PROVIDER al atributo de Settings donde vive su API key.
_PROVIDER_API_KEY_ATTR = {
    "google": "google_api_key",
    "groq": "groq_api_key",
    "openrouter": "openrouter_api_key",
    "anthropic": "anthropic_api_key",
}


def get_api_key(settings: Settings) -> str:
    """API key correspondiente al proveedor activo (`Settings.llm_provider`)."""
    attr = _PROVIDER_API_KEY_ATTR.get(settings.llm_provider)
    if attr is None:
        raise ValueError(f"Proveedor LLM desconocido: '{settings.llm_provider}'")
    return getattr(settings, attr)


def create_llm_provider(settings: Settings, system_prompt: str | None = None) -> LLMProvider:
    """Instancia el LLMProvider seleccionado vía `Settings.llm_provider`."""
    api_key = get_api_key(settings)

    if settings.llm_provider == "google":
        return GoogleProvider(api_key=api_key, model=settings.model, system_prompt=system_prompt)

    if settings.llm_provider == "groq":
        return OpenAICompatibleProvider(
            api_key=api_key,
            model=settings.model,
            base_url=GROQ_BASE_URL,
            system_prompt=system_prompt,
        )

    if settings.llm_provider == "openrouter":
        return OpenAICompatibleProvider(
            api_key=api_key,
            model=settings.model,
            base_url=OPENROUTER_BASE_URL,
            system_prompt=system_prompt,
            default_headers={"X-Title": "JARVIS"},
        )

    if settings.llm_provider == "anthropic":
        return AnthropicProvider(api_key=api_key, model=settings.model, system_prompt=system_prompt)

    raise ValueError(f"Proveedor LLM desconocido: '{settings.llm_provider}'")
