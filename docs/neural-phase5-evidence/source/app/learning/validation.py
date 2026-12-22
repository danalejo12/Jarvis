"""Lightweight validation shared by the app and isolated offline laboratory."""
from __future__ import annotations

import re

_SECRET = re.compile(
    r"(?i)(?:password|contrase[nñ]a|api[_ -]?key|secret|token|authorization)"
    r"[\"']?\s*[=:]\s*\S+|\b(?:sk-[\w-]{12,}|gh[pousr]_[\w]{16,}|AKIA[A-Z0-9]{16})"
    r"|-----BEGIN [\w ]*PRIVATE KEY-----|\bBearer\s+\S+"
    r"|(?:contrase[nñ]a|password|clave secreta)\s+(?:es|is)\s+\S+"
)


def validate_text(*values: str) -> None:
    for value in values:
        if not value.strip() or len(value) > 24000:
            raise ValueError("Texto vacío o demasiado grande (máximo 24000 caracteres).")
        if _SECRET.search(value):
            raise ValueError("Posible secreto: no se guarda ni exporta esta experiencia.")


_PRIVATE = re.compile(
    r"(?i)[\w.+-]+@[\w.-]+\.[a-z]{2,}|(?:[a-z]:[\\/]users[\\/]|/home/|/users/)"
    r"|\b(?:c[eé]dula|pasaporte|dni|tarjeta|tel[eé]fono|celular|direcci[oó]n particular)\s*[:#=]?\s*\d"
    r"|\b(?:\d{1,3}\.){3}\d{1,3}\b|\b(?:\d[ -]?){10,19}\b"
)


def validate_training_text(*values: str) -> None:
    """Stricter export gate. Human consent remains necessary; PII detection is heuristic."""
    validate_text(*values)
    if any(_PRIVATE.search(value) for value in values):
        raise ValueError("Posible dato privado: excluido del dataset de entrenamiento.")
