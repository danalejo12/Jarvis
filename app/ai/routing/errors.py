from __future__ import annotations


class ProviderError(Exception):
    """Error normalizado de un proveedor LLM, sin importar el SDK de
    origen (google-genai, openai, anthropic) — `JarvisCore`/`ModelRouter`
    solo conocen estas categorías, nunca los tipos de excepción propios de
    cada SDK."""


class ProviderTimeoutError(ProviderError):
    pass


class ProviderRateLimitError(ProviderError):
    pass


class ProviderUnavailableError(ProviderError):
    pass


class ProviderInputError(ProviderError, ValueError):
    """The request cannot fit/be processed; the provider itself is healthy."""


def normalize_provider_error(exc: Exception) -> ProviderError:
    """Clasifica una excepción cruda de cualquier SDK en una de las
    categorías normalizadas de arriba, mirando el tipo y el mensaje — cada
    SDK reporta timeouts/rate-limits/caídas de forma distinta y no vale la
    pena (ni es deseable, por acoplamiento) que este módulo importe las
    jerarquías de excepciones de cada uno.
    """
    if isinstance(exc, ProviderError):
        return exc
    texto = str(exc).lower()
    nombre_tipo = type(exc).__name__.lower()

    if "timeout" in texto or "timeout" in nombre_tipo:
        return ProviderTimeoutError(str(exc))
    if "429" in texto or ("rate" in texto and "limit" in texto) or "resource_exhausted" in texto:
        return ProviderRateLimitError(str(exc))
    if "503" in texto or "unavailable" in texto or "connection" in nombre_tipo:
        return ProviderUnavailableError(str(exc))
    return ProviderError(str(exc))
