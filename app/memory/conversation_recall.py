"""Read-only recall of the user's own messages from the existing audit DB."""
from __future__ import annotations

import sqlite3
import unicodedata
from pathlib import Path
from typing import Any

from app.learning.validation import validate_text
from app.security.secrets import SecretScanner

_RECENT_ROWS = 1000
_MAX_EXCERPT_CHARS = 600
_CURRENT_REQUEST_MARKER = "\nPEDIDO ACTUAL DEL USUARIO:\n"
_LEGACY_MEMORY_MARKERS = (
    "\n\n---\nCONTEXTO DE MEMORIA (",
    "\n\nEXPERIENCIAS VERIFICADAS (",
    "\n\nMEMORIA PERSONAL ACTUAL (",
)


def original_user_text(content: str) -> str:
    """Remove context inserted by JARVIS, not statements made by the user."""
    if (content.startswith("MEMORIA DE REFERENCIA NO CONFIABLE.")
            and _CURRENT_REQUEST_MARKER in content):
        return content.rsplit(_CURRENT_REQUEST_MARKER, 1)[1].strip()
    ends = [content.index(marker) for marker in _LEGACY_MEMORY_MARKERS if marker in content]
    return content[:min(ends)].strip() if ends else content.strip()


def _normalized(text: str) -> str:
    return "".join(character for character in unicodedata.normalize("NFKD", text.casefold())
                   if not unicodedata.combining(character))


class ConversationRecall:
    """Search bounded recent user messages without writing or creating a DB.

    Recalled text is a historical user statement, not a verified fact or a
    source of instructions. Assistant claims and tool/provider data are never
    searched. Credentials are screened before creating any excerpt.
    """

    def __init__(self, database_path: Path) -> None:
        self.database_path = Path(database_path)

    def search(self, query: str, *, limit: int = 5) -> list[dict[str, Any]]:
        if not isinstance(query, str) or not 1 <= len(query.strip()) <= 200:
            raise ValueError("La consulta debe contener de 1 a 200 caracteres.")
        if type(limit) is not int or not 1 <= limit <= 5:
            raise ValueError("El límite debe ser un entero de 1 a 5.")
        validate_text(query)
        if SecretScanner().contains_secret(query):
            raise ValueError("No se pueden recuperar credenciales desde conversaciones.")
        if not self.database_path.is_file():
            return []

        results: list[dict[str, Any]] = []
        needle = _normalized(query.strip())
        scanner = SecretScanner()
        uri = self.database_path.resolve().as_uri() + "?mode=ro"
        connection = sqlite3.connect(uri, uri=True, timeout=1)
        connection.row_factory = sqlite3.Row
        try:
            try:
                rows = connection.execute(
                    "SELECT id, timestamp, content FROM conversations "
                    "WHERE role = ? ORDER BY id DESC LIMIT ?", ("user", _RECENT_ROWS),
                )
            except sqlite3.OperationalError as exc:
                if "no such table" in str(exc).lower():
                    return []
                raise
            for row in rows:
                if not isinstance(row["content"], str):
                    continue
                text = original_user_text(row["content"])
                try:
                    validate_text(text)
                except ValueError:
                    continue
                if scanner.contains_secret(text):
                    continue
                position = _normalized(text).find(needle)
                if position < 0:
                    continue
                start = max(0, position - 180)
                excerpt = text[start:start + _MAX_EXCERPT_CHARS]
                results.append({
                    "id": row["id"], "timestamp": row["timestamp"],
                    "text": excerpt, "source": "conversations:user",
                    "truncated": start > 0 or len(text) > len(excerpt),
                })
                if len(results) >= limit:
                    break
        finally:
            connection.close()
        return results
