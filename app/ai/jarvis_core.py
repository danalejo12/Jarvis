from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any, Awaitable, Callable

from app.ai.context import ConversationContext
from app.ai.conversation_validator import ConversationValidationError, sanitize_messages, validate_messages
from app.ai.headroom_compression import compress_context
from app.ai.routing.errors import ProviderUnavailableError
from app.core.logging_setup import get_logger
from app.interfaces.llm_provider import LLMProvider, Message, ToolCall, ToolResult
from app.interfaces.tool import Tool
from app.security.permissions import PermissionManager
from app.tools.router import ToolRouter

if TYPE_CHECKING:
    from app.knowledge.rag import CitationManager, Retriever

MAX_TOOL_ITERATIONS = 8

log = get_logger("jarvis_core")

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

# Verificado en vivo: un proveedor puede devolver una respuesta vacía (sin
# texto Y sin tool_calls) — no es un error que lance excepción, es un
# `LLMResponse` "válido" pero vacío. Guardarlo tal cual en el historial deja
# un mensaje de assistant completamente vacío, que `validate_messages()`
# rechaza en TODOS los turnos siguientes (no solo este) hasta que se
# reinicie o se limpie el chat — un solo hueco vacío tumbaba la conversación
# entera. Mismo tratamiento que MENSAJE_MODO_DEGRADADO: nunca se persiste
# vacío.
MENSAJE_RESPUESTA_VACIA = (
    "El modelo de IA devolvió una respuesta vacía — puede pasar ocasionalmente. "
    "Probá repetir el mensaje."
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
        *,
        headroom_enabled: bool = False,
        model_name: str = "gpt-4o",
        retriever: "Retriever | None" = None,
        citations: "CitationManager | None" = None,
        rag_top_k: int = 5,
    ) -> None:
        self._provider = provider
        self._context = context
        self._permissions = permission_manager
        self._headroom_enabled = headroom_enabled
        self._model_name = model_name
        self._retriever = retriever
        self._citations = citations
        self._rag_top_k = rag_top_k
        # Fase 2 (Tool Infrastructure): la orquestación de ejecución de
        # tools (validación, permisos, confirmación, auditoría, hooks) vive
        # en ToolRouter — JarvisCore solo lo arma y le reenvía sus propios
        # hooks públicos, que no cambiaron de nombre ni de timing.
        self._router = ToolRouter(permission_manager=permission_manager)
        for tool in (tools or {}).values():
            self._router.register(tool)
        # Fase 12 Definitiva (Desktop): hooks opcionales para que un
        # consumidor externo (hoy ApplicationController) sepa qué tool se
        # está por ejecutar y cómo terminó, sin que JarvisCore conozca nada
        # de GUI ni de EventBus — mismo patrón que AutomationEngine.on_result.
        self.on_tool_start: Callable[[str, dict[str, Any]], Awaitable[None]] | None = None
        self.on_tool_finished: Callable[[str, bool, str], Awaitable[None]] | None = None
        # Agent Runtime Foundation: avisan cuando una autorización de riesgo
        # MEDIUM+ está en curso (posiblemente bloqueando en espera del
        # usuario) y cuándo se resolvió — para SAFE/LOW nunca se disparan,
        # porque `PermissionManager.authorize()` las resuelve sin bloquear
        # nunca (avisar "esperando confirmación" ahí sería engañoso).
        self.on_confirmation_pending: Callable[[str, dict[str, Any]], Awaitable[None]] | None = None
        self.on_confirmation_resolved: Callable[[str, bool], Awaitable[None]] | None = None

    @property
    def tools(self) -> dict[str, Tool]:
        return {tool.name: tool for tool in self._router.list_tools()}

    @property
    def tool_router(self) -> ToolRouter:
        """Acceso de solo lectura al router real (Fase Mission Control): la
        GUI lo usa como única fuente de verdad para el panel de
        Herramientas (incluido enabled/disabled), en vez de mantener un
        segundo registro."""
        return self._router

    @property
    def provider(self) -> LLMProvider:
        return self._provider

    @property
    def has_permission_manager(self) -> bool:
        return self._permissions is not None

    def new_chat(self) -> None:
        """Empieza una conversación nueva (Fase E: Desktop Access — "New
        Chat" de la bandeja): vacía el historial que ve el LLM sin tocar
        ninguna otra parte del estado (tools, permisos, proveedor)."""
        self._context.clear()

    async def think(self, user_input: str) -> str:
        # Second Brain (Fase 2 RAG): antes de enviar al LLM, recuperar
        # evidencia relevante de la memoria del usuario. Si hay retriever
        # configurado y evidencia disponible, se inyecta como contexto en el
        # mensaje — el LLM recibe la información como si el usuario se la
        # hubiera dado, sin saber que vino de la memoria. Si no hay evidencia
        # (o no hay retriever), el LLM responde de conocimiento general.
        rag_context = ""
        if self._retriever is not None and self._citations is not None:
            from app.knowledge.rag_integration import build_rag_context, inject_context

            rag_context, evidence_set = build_rag_context(
                self._retriever, self._citations, user_input, top_k=self._rag_top_k,
            )
            if rag_context:
                log.info(
                    "[RAG] %d evidencias recuperadas para '%s' (confianza: %.0f%%)",
                    len(evidence_set.evidences), user_input[:50], evidence_set.confidence * 100,
                )

        effective_input = inject_context(user_input, rag_context) if rag_context else user_input
        self._context.add_user_message(effective_input)

        for _ in range(MAX_TOOL_ITERATIONS):
            messages = self._safe_messages()
            if self._headroom_enabled:
                messages = compress_context(messages, model=self._model_name)
            try:
                response = await self._provider.generate(messages, tools=self._tool_schemas())
            except ProviderUnavailableError:
                log.warning("Ningún proveedor de IA disponible — modo degradado.")
                self._context.add_assistant_message(MENSAJE_MODO_DEGRADADO)
                return MENSAJE_MODO_DEGRADADO
            if not response.content and not response.tool_calls:
                log.warning("El proveedor devolvió una respuesta vacía (sin texto ni tool_calls).")
                self._context.add_assistant_message(MENSAJE_RESPUESTA_VACIA)
                return MENSAJE_RESPUESTA_VACIA
            self._context.add_assistant_message(response.content, response.tool_calls)

            if not response.tool_calls:
                return response.content

            results = await self._execute_tools(response.tool_calls)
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
        tools = self._router.list_tools()
        if not tools:
            return None
        return [
            {
                "name": tool.name,
                "description": tool.description,
                "input_schema": tool.input_schema,
            }
            for tool in tools
        ]

    async def _execute_tool(self, call: ToolCall) -> ToolResult:
        result = await self._router.execute(
            call.name,
            call.input,
            on_start=self.on_tool_start,
            on_finished=self.on_tool_finished,
            on_confirmation_pending=self.on_confirmation_pending,
            on_confirmation_resolved=self.on_confirmation_resolved,
        )
        content = result.output if result.success else result.error
        return ToolResult(tool_call_id=call.id, content=str(content), is_error=not result.success, name=call.name)

    async def _execute_tools(self, calls: list[ToolCall]) -> list[ToolResult]:
        """Ejecuta cada tool_call y garantiza que TODAS reciban un
        ToolResult emparejado, incluso si `_execute_tool` lanza una
        excepción inesperada. Verificado en vivo: antes, una excepción a
        mitad de la lista cortaba el resto sin agregar sus resultados —
        esos tool_calls quedaban huérfanos en el historial (ya guardados
        vía `add_assistant_message`, nunca respondidos), y eso rompía
        `validate_messages()` en TODOS los turnos siguientes hasta reiniciar
        la app. `asyncio.CancelledError` se re-lanza igual (cancelación real
        del proceso, no un fallo de la tool) — igual que `LoopDetectedError`/
        `WaitingForInputError` (`app/agent/runtime.py`, import diferido acá
        para evitar el ciclo runtime.py -> jarvis_core.py): son señales de
        control deliberadas de AgentRuntime (pausar la tarea, cortar un
        loop), no fallos reales de la tool — verificado en vivo, capturarlas
        acá rompía la pausa de `preguntar_usuario` y la detección de loops."""
        from app.agent.runtime import LoopDetectedError, WaitingForInputError

        results: list[ToolResult] = []
        for call in calls:
            try:
                results.append(await self._execute_tool(call))
            except asyncio.CancelledError:
                raise
            except (LoopDetectedError, WaitingForInputError):
                raise
            except Exception as exc:  # noqa: BLE001 — cualquier fallo se reporta, nunca se pierde el par
                log.exception("Fallo inesperado ejecutando tool_call '%s'", call.name)
                results.append(
                    ToolResult(tool_call_id=call.id, content=f"Error inesperado: {exc}", is_error=True, name=call.name)
                )
        return results
