from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    input: dict[str, Any]
    # Bolsa de datos opacos específicos de un proveedor que deben viajar de
    # vuelta sin cambios en la siguiente llamada (ej. el `thought_signature`
    # de Gemini). Los proveedores que no lo necesitan la ignoran.
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ToolResult:
    tool_call_id: str
    content: str
    is_error: bool = False
    # Algunos proveedores (Gemini) necesitan el nombre de la tool además del
    # id para poder emparejar la respuesta en su formato de wire.
    name: str = ""


@dataclass(frozen=True)
class Message:
    role: str  # "user" | "assistant" | "system"
    content: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    tool_results: list[ToolResult] = field(default_factory=list)
    # Imágenes adjuntas (Fase 11), como bytes PNG crudos — cada provider las
    # traduce a su propio formato de wire (inline_data/image block/data URI).
    images: list[bytes] = field(default_factory=list)
    # Internal local-budget metadata. Content before this exact trailing
    # request is optional reference memory, never mandatory tool evidence.
    user_request: str | None = None
    # Internal continuation, not a new user turn for local history eviction.
    is_control: bool = False


@dataclass(frozen=True)
class LLMResponse:
    content: str
    tool_calls: list[ToolCall] = field(default_factory=list)
    stop_reason: str = "end_turn"


class LLMProvider(ABC):
    """Contrato del cerebro de JARVIS. Implementado en Fase 2 por proveedores
    concretos (Anthropic, OpenAI, Gemini, modelos locales...)."""

    @abstractmethod
    async def generate(
        self, messages: list[Message], tools: list[dict[str, Any]] | None = None
    ) -> LLMResponse:
        ...
