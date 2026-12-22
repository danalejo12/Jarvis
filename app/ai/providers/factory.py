from __future__ import annotations

from app.core.config import Settings
from app.interfaces.llm_provider import LLMProvider

GROQ_BASE_URL = "https://api.groq.com/openai/v1"
OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"

# Modelos de respaldo para cuando un proveedor NO es el primario (el
# primario usa siempre Settings.model, configurable) — usados por
# `build_all_configured_providers` para armar el `ModelRouter` (Fase 10).
# Deliberadamente no son configurables por separado: agregar
# GROQ_MODEL/OPENROUTER_MODEL/etc. para proveedores de respaldo sería
# config innecesaria cuando el usuario ya puede promoverlos a primario
# (LLM_PROVIDER + MODEL) si quiere elegir otro modelo para ellos.
_FALLBACK_MODEL = {
    "google": "gemini-flash-lite-latest",
    "groq": "llama-3.3-70b-versatile",
    "openrouter": "openai/gpt-oss-20b:free",
    "anthropic": "claude-haiku-4-5",
}

OPENAI_BASE_URL = "https://api.openai.com/v1"

# Placeholder no secreto: el SDK de OpenAI exige un api_key no vacío, pero
# Ollama corre local y no valida ninguna key — nunca se envía a ningún
# servidor externo (base_url siempre apunta a localhost).
OLLAMA_PLACEHOLDER_API_KEY = "ollama"

# Mapea id de proveedor al atributo de Settings donde vive su API key.
# Ollama queda deliberadamente afuera: no usa una key real, se gatilla por
# Settings.ollama_enabled en vez de por la presencia de un secreto — ver
# get_api_key() y build_all_configured_providers() para su manejo especial.
_PROVIDER_API_KEY_ATTR = {
    "google": "google_api_key",
    "groq": "groq_api_key",
    "openrouter": "openrouter_api_key",
    "anthropic": "anthropic_api_key",
    "openai": "openai_api_key",
    "nvidia": "nvidia_api_key",
}


def get_api_key(settings: Settings) -> str:
    """API key correspondiente al proveedor activo (`Settings.llm_provider`)."""
    if settings.llm_provider == "ollama":
        return OLLAMA_PLACEHOLDER_API_KEY
    attr = _PROVIDER_API_KEY_ATTR.get(settings.llm_provider)
    if attr is None:
        raise ValueError(f"Proveedor LLM desconocido: '{settings.llm_provider}'")
    return getattr(settings, attr)


def model_for(provider_id: str, settings: Settings) -> str:
    """Modelo a usar para `provider_id`: el suyo propio si es primario o si
    es un proveedor con un único modelo configurable (NVIDIA, Ollama), o un
    modelo de respaldo razonable si es un proveedor de fallback (ver
    `_FALLBACK_MODEL`)."""
    if provider_id == "nvidia":
        return settings.nvidia_model
    if provider_id == "ollama":
        return settings.ollama_model
    if provider_id == "openai":
        return settings.openai_model
    if provider_id == settings.llm_provider:
        return settings.model
    return _FALLBACK_MODEL[provider_id]


def _build_provider(
    provider_id: str, api_key: str, model: str, settings: Settings, system_prompt: str | None
) -> LLMProvider:
    if provider_id == "google":
        from app.ai.providers.google_provider import GoogleProvider
        return GoogleProvider(api_key=api_key, model=model, system_prompt=system_prompt)

    if provider_id == "groq":
        from app.ai.providers.openai_compatible_provider import OpenAICompatibleProvider
        return OpenAICompatibleProvider(
            api_key=api_key, model=model, base_url=GROQ_BASE_URL, system_prompt=system_prompt
        )

    if provider_id == "openrouter":
        from app.ai.providers.openai_compatible_provider import OpenAICompatibleProvider
        return OpenAICompatibleProvider(
            api_key=api_key,
            model=model,
            base_url=OPENROUTER_BASE_URL,
            system_prompt=system_prompt,
            default_headers={"X-Title": "JARVIS"},
        )

    if provider_id == "anthropic":
        from app.ai.providers.anthropic_provider import AnthropicProvider
        return AnthropicProvider(api_key=api_key, model=model, system_prompt=system_prompt)

    if provider_id == "openai":
        # OpenAI habla el mismo formato Chat Completions que ya implementa
        # OpenAICompatibleProvider (usado hoy para Groq/OpenRouter/NVIDIA/
        # Ollama) — es, literalmente, el formato de referencia del que todos
        # esos son "compatibles". base_url explícito (en vez de dejar el
        # default None del SDK) por consistencia con el resto de las ramas
        # de esta función, todas explícitas.
        from app.ai.providers.openai_compatible_provider import OpenAICompatibleProvider
        return OpenAICompatibleProvider(
            api_key=api_key, model=model, base_url=OPENAI_BASE_URL, system_prompt=system_prompt
        )

    if provider_id == "nvidia":
        # La API de NVIDIA NIM es OpenAI-compatible (ver
        # docs/NVIDIA_EVALUATION.md) — mismo código que Groq/OpenRouter,
        # solo cambia base_url y modelo.
        from app.ai.providers.openai_compatible_provider import OpenAICompatibleProvider
        return OpenAICompatibleProvider(
            api_key=api_key, model=model, base_url=settings.nvidia_base_url, system_prompt=system_prompt
        )

    if provider_id == "ollama":
        # Reutiliza el contrato existente con transporte nativo acotado:
        # descubrimiento por modelo, métricas y loopback obligatorio.
        from app.ai.providers.ollama_provider import OllamaProvider
        return OllamaProvider(model=model, base_url=settings.ollama_base_url, system_prompt=system_prompt)

    raise ValueError(f"Proveedor LLM desconocido: '{provider_id}'")


def create_llm_provider(settings: Settings, system_prompt: str | None = None) -> LLMProvider:
    """Instancia el LLMProvider seleccionado vía `Settings.llm_provider`
    (modo de un solo proveedor, sin routing — sigue siendo el camino que
    usan las automatizaciones y los agentes delegados)."""
    api_key = get_api_key(settings)
    model = model_for(settings.llm_provider, settings)
    return _build_provider(settings.llm_provider, api_key, model, settings, system_prompt)


def build_all_configured_providers(
    settings: Settings, system_prompt: str | None = None
) -> dict[str, LLMProvider]:
    """Instancia un `LLMProvider` por cada proveedor configurado — usado por
    `ModelRouter` (Fase 10) para poder elegir/hacer fallback entre todos
    ellos. El primario (`Settings.llm_provider`) usa `Settings.model`; el
    resto usa un modelo de respaldo razonable (ver `_FALLBACK_MODEL`)
    porque solo se usan como alternativa, no como elección principal del
    usuario.

    Nunca lanza por falta de configuración: un proveedor sin key (o, para
    Ollama, sin `OLLAMA_ENABLED=true`) simplemente no aparece en el
    diccionario resultante — JARVIS sigue funcionando con los que sí estén
    (incluido, en el peor caso, solo el primario).
    """
    providers: dict[str, LLMProvider] = {}
    if settings.llm_provider == "ollama" and not settings.ollama_allow_external_fallback:
        # A local-only session must not even construct remote SDK clients,
        # including when an unrelated shell still holds API credentials.
        return {"ollama": _build_provider(
            "ollama", OLLAMA_PLACEHOLDER_API_KEY, settings.ollama_model, settings, system_prompt
        )}
    for provider_id, key_attr in _PROVIDER_API_KEY_ATTR.items():
        api_key = getattr(settings, key_attr)
        if not api_key:
            continue
        providers[provider_id] = _build_provider(
            provider_id, api_key, model_for(provider_id, settings), settings, system_prompt
        )

    if settings.ollama_enabled or settings.llm_provider == "ollama":
        providers["ollama"] = _build_provider(
            "ollama", OLLAMA_PLACEHOLDER_API_KEY, model_for("ollama", settings), settings, system_prompt
        )

    return providers
