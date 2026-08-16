from __future__ import annotations

from typing import Any, Awaitable, Callable

from app.ai.context import ConversationContext
from app.ai.conversation_validator import ConversationValidationError, sanitize_messages, validate_messages
from app.ai.routing.errors import ProviderUnavailableError
from app.core.logging_setup import get_logger
from app.interfaces.llm_provider import LLMProvider, Message, ToolCall, ToolResult
from app.interfaces.tool import Tool
from app.security.permissions import PermissionManager

MAX_TOOL_ITERATIONS = 8

log = get_logger("jarvis_core")

_ACCESO_DENEGADO = "El usuario no autorizó ejecutar esta herramienta."

# Fase 12 (Offline): cuando ningún proveedor pudo responder (sin internet,
# o todos caídos/agotados), no se propaga la excepción como si fuera un bug
# — se responde con un mensaje claro y se guarda en el historial, igual que
# cualquier otra respuesta del asistente.
MENSAJE_MODO_DEGRADADO = (
    "No tengo acceso a ningún modelo de IA en este momento (sin conexión o "
    "todos los proveedores fallaron). Puedo seguir recibiendo mensajes, "
    "pero no puedo generar una respuesta hasta que la conexión o los "
    "proveedores se recuperen."
)


class JarvisCore:
    """Orquesta el ciclo cerebro: LLM + contexto + tool calling.

    `permission_manager` es opcional (por defecto `None`, sin gate ni
    auditoría — útil en tests). En producción (`main.py`) siempre se pasa
    uno real: antes de ejecutar cualquier tool con riesgo MEDIUM o superior
    pide confirmación al usuario, y registra cada intento (autorizado o no)
    en el audit log.
    """

    def __init__(
        self,
        provider: LLMProvider,
        context: ConversationContext,
        tools: dict[str, Tool] | None = None,
        permission_manager: PermissionManager | None = None,
    ) -> None:
        self._provider = provider
        self._context = context
        self._tools = tools or {}
        self._permissions = permission_manager
        # Fase 12 Definitiva (Desktop): hook opcional para que una GUI sepa
        # qué tool se está por ejecutar, sin que JarvisCore conozca nada de
        # GUI — mismo patrón que AutomationEngine.on_result.
        self.on_tool_start: Callable[[str, dict[str, Any]], Awaitable[None]] | None = None

    @property
    def tools(self) -> dict[str, Tool]:
        return dict(self._tools)

    @property
    def provider(self) -> LLMProvider:
        return self._provider

    @property
    def has_permission_manager(self) -> bool:
        return self._permissions is not None

    async def think(self, user_input: str) -> str:
        self._context.add_user_message(user_input)

        for _ in range(MAX_TOOL_ITERATIONS):
            messages = self._safe_messages()
            try:
                response = await self._provider.generate(messages, tools=self._tool_schemas())
            except ProviderUnavailableError:
                log.warning("Ningún proveedor de IA disponible — modo degradado.")
                self._context.add_assistant_message(MENSAJE_MODO_DEGRADADO)
                return MENSAJE_MODO_DEGRADADO
            self._context.add_assistant_message(response.content, response.tool_calls)

            if not response.tool_calls:
                return response.content

            results = [await self._execute_tool(call) for call in response.tool_calls]
            self._context.add_tool_results(results)

        log.warning("Límite de iteraciones de tool calling alcanzado (%d)", MAX_TOOL_ITERATIONS)
        return response.content

    def _safe_messages(self) -> list[Message]:
        """Última barrera antes de hablar con el proveedor: repara y valida
        el historial. `ConversationContext` ya evita la corrupción al
        truncar (ver `sanitize_messages`), pero esto protege también contra
        cualquier otra fuente de mensajes mal formados en vez de asumir que
        el historial siempre va a llegar bien — si igual queda inválido
        después de reparar, es un bug real y se reporta como tal en vez de
        mandarlo al proveedor a ciegas."""
        messages = sanitize_messages(self._context.messages)
        problems = validate_messages(messages)
        if problems:
            detalle = "\n".join(f"- {p}" for p in problems)
            raise ConversationValidationError(
                f"El historial de conversación quedó en un estado inválido:\n{detalle}"
            )
        return messages

    def _tool_schemas(self) -> list[dict[str, Any]] | None:
        if not self._tools:
            return None
        return [
            {
                "name": tool.name,
                "description": tool.description,
                "input_schema": tool.input_schema,
            }
            for tool in self._tools.values()
        ]

    async def _execute_tool(self, call: ToolCall) -> ToolResult:
        tool = self._tools.get(call.name)
        if tool is None:
            return ToolResult(
                tool_call_id=call.id,
                content=f"Herramienta desconocida: {call.name}",
                is_error=True,
                name=call.name,
            )

        risk_level = tool.risk_for(call.input)
        if self._permissions is not None and not await self._permissions.authorize(tool, call.input):
            self._permissions.log(
                tool_name=tool.name,
                risk_level=risk_level,
                parameters=call.input,
                authorized=False,
                result=_ACCESO_DENEGADO,
            )
            return ToolResult(tool_call_id=call.id, content=_ACCESO_DENEGADO, is_error=True, name=call.name)

        if self.on_tool_start is not None:
            await self.on_tool_start(tool.name, call.input)

        try:
            result = await tool.execute(**call.input)
            content = str(result.error) if not result.success else str(result.output)
        except Exception as exc:  # noqa: BLE001 — cualquier fallo de la tool se reporta al LLM
            log.exception("Error ejecutando la herramienta '%s'", call.name)
            content, result = str(exc), None

        if self._permissions is not None:
            self._permissions.log(
                tool_name=tool.name,
                risk_level=risk_level,
                parameters=call.input,
                authorized=True,
                result=content,
            )

        is_error = result is None or not result.success
        return ToolResult(tool_call_id=call.id, content=content, is_error=is_error, name=call.name)
