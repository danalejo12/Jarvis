from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from app.database.db import connect
from app.interfaces.llm_provider import Message, ToolCall, ToolResult

DEFAULT_MAX_MESSAGES = 40


class ConversationContext:
    """Historial de conversación en memoria de una sesión, persistido en SQLite
    (tabla `conversations`) como registro de auditoría. La memoria real sobre
    Obsidian llega en la Fase 6 — aquí solo se mantiene el contexto necesario
    para que el LLM tenga continuidad dentro de la sesión."""

    def __init__(self, database_path: Path, max_messages: int = DEFAULT_MAX_MESSAGES) -> None:
        self._database_path = database_path
        self._max_messages = max_messages
        self._messages: list[Message] = []

    @property
    def messages(self) -> list[Message]:
        return list(self._messages)

    def add_user_message(self, content: str) -> None:
        self._append(Message(role="user", content=content))

    def add_assistant_message(self, content: str, tool_calls: list[ToolCall] | None = None) -> None:
        self._append(Message(role="assistant", content=content, tool_calls=tool_calls or []))

    def add_tool_results(self, results: list[ToolResult]) -> None:
        self._append(Message(role="user", tool_results=results))

    def _append(self, message: Message) -> None:
        self._messages.append(message)
        if len(self._messages) > self._max_messages:
            self._messages = self._messages[-self._max_messages :]
        self._persist(message)

    def _persist(self, message: Message) -> None:
        if not message.content:
            return
        with connect(self._database_path) as conn:
            conn.execute(
                "INSERT INTO conversations (timestamp, role, content) VALUES (?, ?, ?)",
                (datetime.now(timezone.utc).isoformat(), message.role, message.content),
            )
            conn.commit()
