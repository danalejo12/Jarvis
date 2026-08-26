from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

from app.core.logging_setup import get_logger
from app.interfaces.tool import RiskLevel, Tool
from app.security.permissions import PermissionManager

log = get_logger("tool_router")

_ACCESO_DENEGADO = "El usuario no autorizó ejecutar esta herramienta."

# Callbacks opcionales, mismo contrato que ya usaba JarvisCore desde la
# Fase 12 Definitiva/Fase 1 (Agent Runtime Foundation) — el router pasa a
# ser quien realmente los invoca, pero la firma no cambia.
OnStart = Callable[[str, dict[str, Any]], Awaitable[None]]
OnFinished = Callable[[str, bool, str], Awaitable[None]]
OnConfirmationPending = Callable[[str, dict[str, Any]], Awaitable[None]]
OnConfirmationResolved = Callable[[str, bool], Awaitable[None]]


class ToolRouterError(Exception):
    """Errores de configuración del router (registro) — a diferencia de los
    errores de ejecución de una tool concreta, estos SÍ se lanzan, porque
    indican un bug de quien arma el registro, no algo que el LLM pidió."""


class DuplicateToolError(ToolRouterError):
    pass


@dataclass
class ToolExecutionContext:
    """Correlación opcional con una tarea larga (Fase 1: `AgentRuntime`).
    Ningún campo es obligatorio — callers existentes (`JarvisCore`) no
    pasan ninguno, y el router funciona exactamente igual sin ellos."""

    task_id: str | None = None
    agent_iteration: int | None = None
    request_id: str | None = None


@dataclass
class ToolExecutionResult:
    """Resultado *del router* — envuelve el `app.interfaces.tool.ToolResult`
    (lo que devuelve `Tool.execute()`) con metadata de orquestación. No es
    el mismo `ToolResult` que ya existe en `app/interfaces/tool.py` ni el
    de `app/interfaces/llm_provider.py` — nombrarlo igual hubiera sido
    confuso, hay dos clases con ese nombre y formas distintas ya en el repo.

    `exit_code`/`stdout`/`stderr`/`working_directory` quedan `None` salvo
    que una tool los provea explícitamente algún día — ninguna lo hace
    todavía (incluido `RunCommandTool`, que esta fase no reescribe más
    allá de lo ya hecho en la Fase 1); inventarlos violaría la regla de no
    simular funcionalidad."""

    tool_name: str
    success: bool
    output: Any = None
    error: str | None = None
    duration_seconds: float | None = None
    cancelled: bool = False
    timed_out: bool = False
    metadata: dict[str, Any] = field(default_factory=dict)
    exit_code: int | None = None
    stdout: str | None = None
    stderr: str | None = None
    working_directory: str | None = None


class ToolRouter:
    """Punto único de descubrimiento/validación/ejecución de tools —
    extraído de `JarvisCore._execute_tool()` (Fase 2: Tool Infrastructure).
    No reemplaza `PermissionManager`/`RiskLevel`/`ConfirmationProvider`/
    `FileAccessPolicy`/`SecretScanner`: los usa exactamente igual que
    `JarvisCore` los usaba, ahora desde acá. Las tools en sí no cambian —
    el router es infraestructura de orquestación, el dominio sigue en
    cada `Tool.execute()`.
    """

    def __init__(
        self,
        permission_manager: PermissionManager | None = None,
        event_bus: Any | None = None,
        *,
        default_timeout_seconds: float | None = None,
    ) -> None:
        self._tools: dict[str, Tool] = {}
        self._enabled: dict[str, bool] = {}
        self._permissions = permission_manager
        self._events = event_bus
        self._default_timeout_seconds = default_timeout_seconds

    # --- registro ------------------------------------------------------

    def register(self, tool: Tool) -> None:
        if tool.name in self._tools:
            raise DuplicateToolError(f"Ya hay una tool registrada con el nombre '{tool.name}'.")
        self._tools[tool.name] = tool
        self._enabled[tool.name] = True

    def unregister(self, name: str) -> bool:
        if name not in self._tools:
            return False
        del self._tools[name]
        self._enabled.pop(name, None)
        return True

    def get(self, name: str) -> Tool | None:
        return self._tools.get(name)

    def has(self, name: str) -> bool:
        return name in self._tools

    def list_tools(self) -> list[Tool]:
        return list(self._tools.values())

    def enable(self, name: str) -> None:
        if name in self._tools:
            self._enabled[name] = True

    def disable(self, name: str) -> None:
        if name in self._tools:
            self._enabled[name] = False

    def is_enabled(self, name: str) -> bool:
        return self._enabled.get(name, False)

    # --- ejecución -------------------------------------------------------

    async def execute(
        self,
        name: str,
        parameters: dict[str, Any],
        *,
        context: ToolExecutionContext | None = None,
        on_start: OnStart | None = None,
        on_finished: OnFinished | None = None,
        on_confirmation_pending: OnConfirmationPending | None = None,
        on_confirmation_resolved: OnConfirmationResolved | None = None,
        timeout_seconds: float | None = None,
    ) -> ToolExecutionResult:
        parameters = parameters or {}
        context = context or ToolExecutionContext()

        # 1. Existe
        tool = self._tools.get(name)
        if tool is None:
            return self._error_result(name, "tool_not_found", f"Herramienta desconocida: {name}")

        # 2. Argumentos válidos (chequeo mínimo: claves requeridas presentes
        # — no es validación completa de JSON Schema, a propósito, ver plan).
        faltantes = [
            key for key in tool.input_schema.get("required", []) if key not in parameters
        ]
        if faltantes:
            mensaje = f"Faltan parámetros requeridos para '{name}': {', '.join(faltantes)}."
            return self._error_result(name, "invalid_arguments", mensaje)

        # 3. Habilitada
        if not self.is_enabled(name):
            return self._error_result(name, "tool_disabled", f"La herramienta '{name}' está deshabilitada.")

        risk_level = tool.risk_for(parameters)

        # 4-5. Permiso + confirmación (idéntico a JarvisCore._execute_tool
        # antes de esta fase — movido acá, no reescrito).
        pide_confirmacion = self._permissions is not None and risk_level >= RiskLevel.MEDIUM
        if pide_confirmacion and on_confirmation_pending is not None:
            await on_confirmation_pending(name, parameters)

        if self._permissions is not None:
            autorizado = await self._permissions.authorize(tool, parameters)
            if pide_confirmacion and on_confirmation_resolved is not None:
                await on_confirmation_resolved(name, autorizado)
            if not autorizado:
                self._permissions.log(
                    tool_name=name, risk_level=risk_level, parameters=parameters,
                    authorized=False, result=_ACCESO_DENEGADO,
                )
                return self._error_result(name, "permission_denied", _ACCESO_DENEGADO)

        if on_start is not None:
            await on_start(name, parameters)
        self._publish("tool.started", name, context)

        efectivo_timeout = timeout_seconds if timeout_seconds is not None else self._default_timeout_seconds
        inicio = time.monotonic()
        try:
            if efectivo_timeout is not None:
                domain_result = await asyncio.wait_for(tool.execute(**parameters), timeout=efectivo_timeout)
            else:
                domain_result = await tool.execute(**parameters)
        except TimeoutError:
            duracion = time.monotonic() - inicio
            mensaje = f"La herramienta '{name}' superó el timeout de {efectivo_timeout}s."
            self._publish("tool.timeout", name, context, duration_seconds=duracion)
            if on_finished is not None:
                await on_finished(name, False, mensaje)
            return self._error_result(name, "timeout", mensaje, duration_seconds=duracion, timed_out=True)
        except asyncio.CancelledError:
            duracion = time.monotonic() - inicio
            self._publish("tool.cancelled", name, context, duration_seconds=duracion)
            raise  # nunca se traga: "cancellation must not silently become success"
        except Exception as exc:  # noqa: BLE001 — cualquier fallo de la tool se reporta, no se esconde
            duracion = time.monotonic() - inicio
            log.exception("Error ejecutando la herramienta '%s'", name)
            mensaje = str(exc)
            if self._permissions is not None:
                self._permissions.log(
                    tool_name=name, risk_level=risk_level, parameters=parameters,
                    authorized=True, result=mensaje,
                )
            self._publish("tool.failed", name, context, duration_seconds=duracion)
            if on_finished is not None:
                await on_finished(name, False, mensaje)
            return self._error_result(name, "tool_execution_error", mensaje, duration_seconds=duracion)

        duracion = time.monotonic() - inicio
        contenido = str(domain_result.error) if not domain_result.success else str(domain_result.output)

        if self._permissions is not None:
            self._permissions.log(
                tool_name=name, risk_level=risk_level, parameters=parameters,
                authorized=True, result=contenido,
            )

        if on_finished is not None:
            await on_finished(name, domain_result.success, contenido)

        if domain_result.success:
            self._publish("tool.finished", name, context, duration_seconds=duracion)
        else:
            self._publish("tool.failed", name, context, duration_seconds=duracion)

        return ToolExecutionResult(
            tool_name=name,
            success=domain_result.success,
            output=domain_result.output if domain_result.success else None,
            error=None if domain_result.success else contenido,
            duration_seconds=duracion,
        )

    # --- helpers ---------------------------------------------------------

    def _error_result(
        self, name: str, error_type: str, message: str, *, duration_seconds: float | None = None,
        timed_out: bool = False,
    ) -> ToolExecutionResult:
        return ToolExecutionResult(
            tool_name=name,
            success=False,
            error=message,
            duration_seconds=duration_seconds,
            timed_out=timed_out,
            metadata={"error_type": error_type},
        )

    def _publish(self, event_type: str, tool_name: str, context: ToolExecutionContext, **extra: Any) -> None:
        if self._events is None:
            return
        # A propósito, nunca se incluyen `parameters`/`output` acá — el
        # pedido pide explícitamente no filtrar secretos hacia los
        # eventos; quien necesita el resultado completo lo recibe del
        # valor de retorno de execute(), no del EventBus.
        payload = {
            "tool_name": tool_name,
            "task_id": context.task_id,
            "agent_iteration": context.agent_iteration,
            "request_id": context.request_id,
            **extra,
        }
        try:
            from app.application.events import Event

            self._events.publish(Event(event_type, payload))
        except Exception:
            log.debug("No se pudo publicar el evento '%s' del router.", event_type, exc_info=True)
