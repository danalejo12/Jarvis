from __future__ import annotations

from typing import Any

from app.ai.context import ConversationContext
from app.core.logging_setup import get_logger
from app.interfaces.llm_provider import LLMProvider, ToolCall, ToolResult
from app.interfaces.tool import Tool
from app.security.permissions import PermissionManager

MAX_TOOL_ITERATIONS = 8

log = get_logger("jarvis_core")

_ACCESO_DENEGADO = "El usuario no autorizó ejecutar esta herramienta."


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

    async def think(self, user_input: str) -> str:
        self._context.add_user_message(user_input)

        for _ in range(MAX_TOOL_ITERATIONS):
            response = await self._provider.generate(
                self._context.messages, tools=self._tool_schemas()
            )
            self._context.add_assistant_message(response.content, response.tool_calls)

            if not response.tool_calls:
                return response.content

            results = [await self._execute_tool(call) for call in response.tool_calls]
            self._context.add_tool_results(results)

        log.warning("Límite de iteraciones de tool calling alcanzado (%d)", MAX_TOOL_ITERATIONS)
        return response.content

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

        if self._permissions is not None and not await self._permissions.authorize(tool):
            self._permissions.log(
                tool_name=tool.name,
                risk_level=tool.risk_level,
                parameters=call.input,
                authorized=False,
                result=_ACCESO_DENEGADO,
            )
            return ToolResult(tool_call_id=call.id, content=_ACCESO_DENEGADO, is_error=True, name=call.name)

        try:
            result = await tool.execute(**call.input)
            content = str(result.error) if not result.success else str(result.output)
        except Exception as exc:  # noqa: BLE001 — cualquier fallo de la tool se reporta al LLM
            log.exception("Error ejecutando la herramienta '%s'", call.name)
            content, result = str(exc), None

        if self._permissions is not None:
            self._permissions.log(
                tool_name=tool.name,
                risk_level=tool.risk_level,
                parameters=call.input,
                authorized=True,
                result=content,
            )

        is_error = result is None or not result.success
        return ToolResult(tool_call_id=call.id, content=content, is_error=is_error, name=call.name)
