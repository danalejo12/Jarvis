from __future__ import annotations

import re


class SecretScanner:
    """Detector conservador: bloquea contenido sospechoso antes de devolverlo al LLM."""

    _PATTERNS = (
        re.compile(r"-----BEGIN (?:[A-Z ]+ )?PRIVATE KEY-----"),
        re.compile(r"\b(?:sk|rk|gsk)_[A-Za-z0-9_-]{16,}\b"),
        re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b", re.IGNORECASE),
        re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
        re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b"),
        re.compile(r"(?im)^\s*(?:api[_-]?key|token|password|secret)\s*[:=]\s*\S+"),
    )

    def contains_secret(self, content: str) -> bool:
        return any(pattern.search(content) for pattern in self._PATTERNS)
