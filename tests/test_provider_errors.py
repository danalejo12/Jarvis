from __future__ import annotations

from app.ai.routing.errors import (
    ProviderError,
    ProviderRateLimitError,
    ProviderTimeoutError,
    ProviderUnavailableError,
    normalize_provider_error,
)


def test_normalizes_timeout_by_message():
    error = normalize_provider_error(Exception("Request timeout after 30s"))
    assert isinstance(error, ProviderTimeoutError)


def test_normalizes_timeout_by_exception_type_name():
    class ReadTimeout(Exception):
        pass

    error = normalize_provider_error(ReadTimeout("boom"))
    assert isinstance(error, ProviderTimeoutError)


def test_normalizes_rate_limit_by_status_code():
    error = normalize_provider_error(Exception("429 Too Many Requests"))
    assert isinstance(error, ProviderRateLimitError)


def test_normalizes_rate_limit_by_gemini_resource_exhausted():
    error = normalize_provider_error(Exception("RESOURCE_EXHAUSTED: quota exceeded"))
    assert isinstance(error, ProviderRateLimitError)


def test_normalizes_unavailable_by_status_code():
    error = normalize_provider_error(Exception("503 Service Unavailable"))
    assert isinstance(error, ProviderUnavailableError)


def test_normalizes_connection_error_by_type_name():
    class ConnectionFailedError(Exception):
        pass

    error = normalize_provider_error(ConnectionFailedError("no se pudo conectar"))
    assert isinstance(error, ProviderUnavailableError)


def test_falls_back_to_generic_provider_error():
    error = normalize_provider_error(Exception("algo raro pasó"))
    assert type(error) is ProviderError


def test_preserves_the_original_message():
    error = normalize_provider_error(Exception("400 INVALID_ARGUMENT: mensaje específico"))
    assert "mensaje específico" in str(error)
