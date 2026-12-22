"""Redacci\u00f3n defensiva para registros y mensajes de integraciones."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

_SENSITIVE_NAMES = {"api_key", "apikey", "authorization", "cookie", "password", "secret", "token"}
_REDACTED = "[REDACTED]"


def redact_sensitive(value: Any) -> Any:
    """Devuelve una copia segura para logs sin modificar el objeto original."""
    if isinstance(value, Mapping):
        return {
            str(key): _REDACTED if _is_sensitive_key(str(key)) else redact_sensitive(item)
            for key, item in value.items()
        }
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        return [redact_sensitive(item) for item in value]
    return value


def _is_sensitive_key(key: str) -> bool:
    normalized = key.casefold().replace("-", "_")
    return any(name in normalized for name in _SENSITIVE_NAMES)
