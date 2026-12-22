from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from app.ai.conversation_validator import sanitize_messages
from app.database.db import connect
from app.interfaces.llm_provider import Message, ToolCall, ToolResult

# Con turnos de hasta 25 rondas de herramientas (2 mensajes por ronda), 40
# dejaba fuera la propia pregunta del usuario a mitad del turno.
DEFAULT_MAX_MESSAGES = 80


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

    def add_user_message(self, content: str, images: list[bytes] | None = None, *,
                         user_request: str | None = None, is_control: bool = False) -> None:
        self._append(Message(role="user", content=content, images=images or [],
                             user_request=user_request, is_control=is_control))

    def add_assistant_message(self, content: str, tool_calls: list[ToolCall] | None = None) -> None:
        self._append(Message(role="assistant", content=content, tool_calls=tool_calls or []))

    def add_tool_results(self, results: list[ToolResult]) -> None:
        self._append(Message(role="user", tool_results=results))

    def clear(self) -> None:
        """Vacía el historial en memoria que se le manda al LLM (Fase E:
        "Nueva conversación" desde la bandeja). No borra los registros ya
        persistidos en `conversations` — esa tabla es auditoría, no el
        contexto activo, y una nueva conversación no debería reescribir
        historia real."""
        self._messages = []

    def _append(self, message: Message) -> None:
        self._messages.append(message)
        if len(self._messages) > self._max_messages:
            # No alcanza con `messages[-max:]` a lo bruto: si el corte cae
            # entre una llamada a una tool y su respuesta, el proveedor
            # (Gemini) rechaza TODA la conversación con 400 desde ahí en
            # adelante ("function response turn debe venir inmediatamente
            # después de un function call turn"). sanitize_messages()
            # descarta también el tool_results huérfano que haya quedado
            # como primer mensaje tras el recorte.
            recortados = self._messages[-self._max_messages :]
            # La pregunta que abrió el turno en curso nunca se pierde: sin ella
            # el modelo responde como si nadie le hubiera pedido nada.
            pregunta = _last_user_question(self._messages)
            if pregunta is not None and not any(m is pregunta for m in recortados):
                resto = recortados[1:]
                while resto and resto[0].tool_results:
                    resto = resto[1:]  # resultados huérfanos de una llamada recortada
                recortados = [pregunta, *resto]
            self._messages = sanitize_messages(recortados)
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


def _last_user_question(messages: list[Message]) -> Message | None:
    """Último mensaje del usuario con texto (no un bloque de resultados de tools)."""
    for message in reversed(messages):
        if message.role == "user" and message.content and not message.tool_results and not message.is_control:
            return message
    return None
