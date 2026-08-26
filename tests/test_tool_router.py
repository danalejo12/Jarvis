from __future__ import annotations

import asyncio
from typing import Any

import pytest

from app.application.events import Event, EventBus
from app.database.db import init_db
from app.interfaces.tool import RiskLevel, Tool, ToolResult
from app.security.audit import AuditLogger
from app.security.confirmation import AutoDenyConfirmationProvider
from app.security.permissions import PermissionManager
from app.tools.router import (
    DuplicateToolError,
    ToolExecutionContext,
    ToolRouter,
)


class _EchoTool(Tool):
    name = "echo"
    description = "Devuelve el texto recibido"
    risk_level = RiskLevel.SAFE
    input_schema = {
        "type": "object",
        "properties": {"text": {"type": "string"}},
        "required": ["text"],
    }

    async def execute(self, **kwargs: Any) -> ToolResult:
        return ToolResult(success=True, output=kwargs["text"])


class _FailingTool(Tool):
    name = "boom"
    description = "Siempre falla al ejecutar"
    risk_level = RiskLevel.SAFE
    input_schema = {"type": "object", "properties": {}}

    async def execute(self, **kwargs: Any) -> ToolResult:
        raise RuntimeError("fallo simulado")


class _DomainFailureTool(Tool):
    """A diferencia de _FailingTool, no lanza — devuelve success=False,
    como una tool que valida su propia entrada y reporta un error de
    dominio (ej. ReadFileTool con un archivo que no existe)."""

    name = "domain_fail"
    description = "Devuelve un ToolResult de fallo sin lanzar"
    risk_level = RiskLevel.SAFE
    input_schema = {"type": "object", "properties": {}}

    async def execute(self, **kwargs: Any) -> ToolResult:
        return ToolResult(success=False, error="no se pudo hacer la operacion")


class _MediumRiskTool(Tool):
    name = "escribir_algo"
    description = "Tool de prueba con riesgo MEDIUM"
    risk_level = RiskLevel.MEDIUM
    input_schema = {"type": "object", "properties": {}}

    async def execute(self, **kwargs: Any) -> ToolResult:
        return ToolResult(success=True, output="hecho")


class _BlockedTool(Tool):
    name = "comando_peligroso"
    description = "Tool de prueba con riesgo BLOCKED"
    risk_level = RiskLevel.BLOCKED
    input_schema = {"type": "object", "properties": {}}

    async def execute(self, **kwargs: Any) -> ToolResult:
        return ToolResult(success=True, output="deberia haber pedido confirmacion")


class _SlowTool(Tool):
    name = "lento"
    description = "Tarda un rato en terminar"
    risk_level = RiskLevel.SAFE
    input_schema = {"type": "object", "properties": {}}

    def __init__(self, seconds: float) -> None:
        self._seconds = seconds

    async def execute(self, **kwargs: Any) -> ToolResult:
        await asyncio.sleep(self._seconds)
        return ToolResult(success=True, output="listo")


class _SecretLeakingResultTool(Tool):
    name = "con_secreto"
    description = "Devuelve un resultado que contiene un valor sensible de prueba"
    risk_level = RiskLevel.SAFE
    input_schema = {"type": "object", "properties": {}}

    async def execute(self, **kwargs: Any) -> ToolResult:
        return ToolResult(success=True, output="sk-super-secreto-de-prueba-123456")


def _fake_confirmation(answer: bool):
    class _Confirmation:
        def __init__(self) -> None:
            self.asked = False
            self.messages: list[str] = []

        async def confirm(self, message: str) -> bool:
            self.asked = True
            self.messages.append(message)
            return answer

    return _Confirmation()


def _permission_manager(tmp_path, *, answer: bool = True, confirm_medium_risk: bool = True) -> tuple[PermissionManager, Any]:
    confirmation = _fake_confirmation(answer)
    db_path = tmp_path / "jarvis.db"
    if not db_path.exists():
        init_db(db_path)
    audit = AuditLogger(db_path)
    return PermissionManager(confirmation, audit, confirm_medium_risk=confirm_medium_risk), confirmation


# --- 1-5: registro -----------------------------------------------------


def test_register_and_get():
    router = ToolRouter()
    tool = _EchoTool()

    router.register(tool)

    assert router.get("echo") is tool


def test_register_enables_the_tool_by_default():
    router = ToolRouter()
    router.register(_EchoTool())

    assert router.is_enabled("echo") is True


def test_duplicate_registration_raises():
    router = ToolRouter()
    router.register(_EchoTool())

    with pytest.raises(DuplicateToolError):
        router.register(_EchoTool())


def test_unregister_removes_the_tool_and_returns_true():
    router = ToolRouter()
    router.register(_EchoTool())

    assert router.unregister("echo") is True
    assert router.get("echo") is None
    assert router.has("echo") is False


def test_unregister_unknown_tool_returns_false():
    router = ToolRouter()

    assert router.unregister("no-existe") is False


def test_has_reflects_registration_state():
    router = ToolRouter()
    assert router.has("echo") is False

    router.register(_EchoTool())
    assert router.has("echo") is True


def test_list_tools_returns_every_registered_tool():
    router = ToolRouter()
    router.register(_EchoTool())
    router.register(_FailingTool())

    names = {t.name for t in router.list_tools()}
    assert names == {"echo", "boom"}


def test_enable_disable_round_trip():
    router = ToolRouter()
    router.register(_EchoTool())

    router.disable("echo")
    assert router.is_enabled("echo") is False

    router.enable("echo")
    assert router.is_enabled("echo") is True


# --- 6-9: ejecución básica ------------------------------------------------


async def test_invalid_tool_returns_tool_not_found_without_raising():
    router = ToolRouter()

    result = await router.execute("no-existe", {})

    assert result.success is False
    assert "no-existe" in result.error
    assert result.metadata["error_type"] == "tool_not_found"


async def test_invalid_arguments_returns_error_without_calling_execute():
    router = ToolRouter()
    calls: list[dict] = []

    class _RecordingTool(_EchoTool):
        async def execute(self, **kwargs: Any) -> ToolResult:
            calls.append(kwargs)
            return await super().execute(**kwargs)

    router.register(_RecordingTool())

    result = await router.execute("echo", {})  # falta "text", que es requerido

    assert result.success is False
    assert result.metadata["error_type"] == "invalid_arguments"
    assert calls == []  # nunca se llegó a invocar la tool


async def test_successful_execution_returns_output():
    router = ToolRouter()
    router.register(_EchoTool())

    result = await router.execute("echo", {"text": "hola"})

    assert result.success is True
    assert result.output == "hola"
    assert result.error is None
    assert result.duration_seconds is not None


async def test_failed_execution_tool_raises_exception():
    router = ToolRouter()
    router.register(_FailingTool())

    result = await router.execute("boom", {})

    assert result.success is False
    assert "fallo simulado" in result.error
    assert result.metadata["error_type"] == "tool_execution_error"


async def test_failed_execution_tool_returns_domain_failure_without_raising():
    router = ToolRouter()
    router.register(_DomainFailureTool())

    result = await router.execute("domain_fail", {})

    assert result.success is False
    assert "no se pudo" in result.error


async def test_disabled_tool_is_rejected():
    router = ToolRouter()
    router.register(_EchoTool())
    router.disable("echo")

    result = await router.execute("echo", {"text": "hola"})

    assert result.success is False
    assert result.metadata["error_type"] == "tool_disabled"


# --- 10-11: timeout / cancelación ------------------------------------------


async def test_timeout_marks_result_as_timed_out():
    router = ToolRouter()
    router.register(_SlowTool(seconds=5))

    result = await router.execute("lento", {}, timeout_seconds=0.2)

    assert result.success is False
    assert result.timed_out is True
    assert result.metadata["error_type"] == "timeout"


async def test_default_timeout_seconds_applies_when_no_per_call_override():
    router = ToolRouter(default_timeout_seconds=0.2)
    router.register(_SlowTool(seconds=5))

    result = await router.execute("lento", {})

    assert result.timed_out is True


async def test_no_timeout_by_default_lets_a_tool_run_past_a_short_wait():
    router = ToolRouter()  # sin default_timeout_seconds ni override
    router.register(_SlowTool(seconds=0.3))

    result = await router.execute("lento", {})

    assert result.success is True  # no se cortó, corrió hasta terminar


async def test_cancelling_execute_propagates_cancelled_error_not_swallowed():
    router = ToolRouter()
    router.register(_SlowTool(seconds=5))

    task = asyncio.ensure_future(router.execute("lento", {}))
    await asyncio.sleep(0.05)
    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task


# --- 12-14: permisos / confirmación -----------------------------------------


async def test_permission_denied_returns_error_result(tmp_path):
    permissions, confirmation = _permission_manager(tmp_path, answer=False)
    router = ToolRouter(permission_manager=permissions)
    router.register(_MediumRiskTool())

    result = await router.execute("escribir_algo", {})

    assert result.success is False
    assert result.metadata["error_type"] == "permission_denied"
    assert confirmation.asked is True


async def test_confirmation_pending_hook_fires_for_medium_risk(tmp_path):
    permissions, _ = _permission_manager(tmp_path, answer=True)
    router = ToolRouter(permission_manager=permissions)
    router.register(_MediumRiskTool())
    pending: list[tuple[str, dict]] = []

    async def _on_pending(name: str, params: dict) -> None:
        pending.append((name, params))

    await router.execute("escribir_algo", {}, on_confirmation_pending=_on_pending)

    assert pending == [("escribir_algo", {})]


async def test_confirmation_resolved_hook_reports_the_answer(tmp_path):
    permissions, _ = _permission_manager(tmp_path, answer=True)
    router = ToolRouter(permission_manager=permissions)
    router.register(_MediumRiskTool())
    resolved: list[tuple[str, bool]] = []

    async def _on_resolved(name: str, authorized: bool) -> None:
        resolved.append((name, authorized))

    await router.execute("escribir_algo", {}, on_confirmation_resolved=_on_resolved)

    assert resolved == [("escribir_algo", True)]


async def test_safe_risk_tool_never_triggers_confirmation_hooks(tmp_path):
    permissions, confirmation = _permission_manager(tmp_path, answer=True)
    router = ToolRouter(permission_manager=permissions)
    router.register(_EchoTool())
    pending: list[Any] = []

    await router.execute("echo", {"text": "hola"}, on_confirmation_pending=lambda *a: pending.append(a))

    assert pending == []
    assert confirmation.asked is False


# --- 15-16: EventBus / correlación de tarea ---------------------------------


def _collect(bus: EventBus) -> list[Event]:
    seen: list[Event] = []
    bus.subscribe("*", seen.append)
    return seen


async def test_eventbus_lifecycle_events_for_success():
    bus = EventBus()
    seen = _collect(bus)
    router = ToolRouter(event_bus=bus)
    router.register(_EchoTool())

    await router.execute("echo", {"text": "hola"})

    tipos = [e.type for e in seen]
    assert tipos == ["tool.started", "tool.finished"]


async def test_eventbus_lifecycle_events_for_failure():
    bus = EventBus()
    seen = _collect(bus)
    router = ToolRouter(event_bus=bus)
    router.register(_FailingTool())

    await router.execute("boom", {})

    tipos = [e.type for e in seen]
    assert tipos == ["tool.started", "tool.failed"]


async def test_eventbus_timeout_event():
    bus = EventBus()
    seen = _collect(bus)
    router = ToolRouter(event_bus=bus)
    router.register(_SlowTool(seconds=5))

    await router.execute("lento", {}, timeout_seconds=0.2)

    assert "tool.timeout" in [e.type for e in seen]


async def test_eventbus_cancelled_event():
    bus = EventBus()
    seen = _collect(bus)
    router = ToolRouter(event_bus=bus)
    router.register(_SlowTool(seconds=5))

    task = asyncio.ensure_future(router.execute("lento", {}))
    await asyncio.sleep(0.05)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert "tool.cancelled" in [e.type for e in seen]


async def test_without_eventbus_no_events_and_no_error():
    router = ToolRouter()  # sin event_bus
    router.register(_EchoTool())

    result = await router.execute("echo", {"text": "hola"})  # no debe lanzar

    assert result.success is True


async def test_task_correlation_fields_appear_in_published_events():
    bus = EventBus()
    seen = _collect(bus)
    router = ToolRouter(event_bus=bus)
    router.register(_EchoTool())
    context = ToolExecutionContext(task_id="t-1", agent_iteration=3, request_id="r-9")

    await router.execute("echo", {"text": "hola"}, context=context)

    started = next(e for e in seen if e.type == "tool.started")
    assert started.payload["task_id"] == "t-1"
    assert started.payload["agent_iteration"] == 3
    assert started.payload["request_id"] == "r-9"


async def test_task_correlation_is_optional():
    bus = EventBus()
    seen = _collect(bus)
    router = ToolRouter(event_bus=bus)
    router.register(_EchoTool())

    await router.execute("echo", {"text": "hola"})  # sin context

    started = next(e for e in seen if e.type == "tool.started")
    assert started.payload["task_id"] is None


# --- 17: compatibilidad con tools reales del proyecto (sin mocks) ----------


async def test_compatibility_with_real_read_write_list_tools(tmp_path):
    from app.security.file_policy import FileAccessPolicy
    from app.tools.files import ListDirectoryTool, ReadFileTool, WriteFileTool

    policy = FileAccessPolicy((tmp_path,))
    router = ToolRouter()
    router.register(WriteFileTool(policy=policy))
    router.register(ReadFileTool(policy=policy))
    router.register(ListDirectoryTool(policy=policy))

    write_result = await router.execute("escribir_archivo", {"ruta": str(tmp_path / "x.txt"), "contenido": "hola"})
    assert write_result.success is True

    read_result = await router.execute("leer_archivo", {"ruta": str(tmp_path / "x.txt")})
    assert read_result.success is True
    assert read_result.output == "hola"

    list_result = await router.execute("listar_carpeta", {"ruta": str(tmp_path)})
    assert list_result.success is True
    assert "x.txt" in list_result.output


async def test_compatibility_with_real_run_command_tool():
    from app.tools.terminal import RunCommandTool

    router = ToolRouter()
    router.register(RunCommandTool())

    result = await router.execute("ejecutar_comando", {"comando": "Write-Output 'desde el router'"})

    assert result.success is True
    assert "desde el router" in result.output


async def test_compatibility_run_command_cancellation_still_kills_the_real_process(tmp_path):
    from app.tools.terminal import RunCommandTool

    marker = tmp_path / "marker.txt"
    router = ToolRouter()
    router.register(RunCommandTool(timeout_seconds=30))
    comando = f"Start-Sleep -Seconds 5; Set-Content -Path '{marker}' -Value 'no-deberia-existir'"

    task = asyncio.ensure_future(router.execute("ejecutar_comando", {"comando": comando}))
    await asyncio.sleep(0.5)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    await asyncio.sleep(5)
    assert not marker.exists()


# --- 18: seguridad — el router nunca se salta el sistema de permisos -------


async def test_blocked_risk_tool_still_requires_confirmation(tmp_path):
    permissions, confirmation = _permission_manager(tmp_path, answer=True)
    router = ToolRouter(permission_manager=permissions)
    router.register(_BlockedTool())

    result = await router.execute("comando_peligroso", {})

    assert confirmation.asked is True
    assert "BLOQUEADO" in confirmation.messages[0]
    assert result.success is True  # se autorizó explícitamente en este test


async def test_blocked_risk_tool_denied_by_default_auto_deny_confirmation(tmp_path):
    db_path = tmp_path / "jarvis.db"
    init_db(db_path)
    audit = AuditLogger(db_path)
    permissions = PermissionManager(AutoDenyConfirmationProvider(), audit)
    router = ToolRouter(permission_manager=permissions)
    router.register(_BlockedTool())

    result = await router.execute("comando_peligroso", {})

    assert result.success is False
    assert result.metadata["error_type"] == "permission_denied"


async def test_without_permission_manager_medium_risk_tool_still_executes():
    # Mismo comportamiento que JarvisCore sin permission_manager (tests):
    # sin gate de permisos configurado, se ejecuta directo — el router no
    # inventa un gate que antes no existía.
    router = ToolRouter()
    router.register(_MediumRiskTool())

    result = await router.execute("escribir_algo", {})

    assert result.success is True


# --- 19: no fuga de secretos hacia los eventos -------------------------------


async def test_secret_in_tool_output_never_appears_in_published_events():
    bus = EventBus()
    seen = _collect(bus)
    router = ToolRouter(event_bus=bus)
    router.register(_SecretLeakingResultTool())

    result = await router.execute("con_secreto", {})

    assert "sk-super-secreto-de-prueba-123456" in str(result.output)  # el caller SÍ lo recibe
    for event in seen:
        assert "sk-super-secreto-de-prueba-123456" not in str(event.payload)


async def test_secret_in_parameters_never_appears_in_published_events():
    bus = EventBus()
    seen = _collect(bus)
    router = ToolRouter(event_bus=bus)
    router.register(_EchoTool())

    await router.execute("echo", {"text": "api_key=sk-otro-secreto-de-prueba"})

    for event in seen:
        assert "sk-otro-secreto-de-prueba" not in str(event.payload)


# --- 20: integración con AgentRuntime (transitiva, vía JarvisCore) --------


async def test_agent_runtime_integration_still_works_through_jarvis_core(tmp_path):
    from app.agent.runtime import AgentRuntime
    from app.agent.task import TaskStatus
    from app.ai.context import ConversationContext
    from app.ai.jarvis_core import JarvisCore
    from app.database.db import init_db
    from app.interfaces.llm_provider import LLMProvider, LLMResponse, Message

    class _ToolCallingProvider(LLMProvider):
        def __init__(self) -> None:
            self._calls = 0

        async def generate(self, messages: list[Message], tools=None) -> LLMResponse:
            from app.interfaces.llm_provider import ToolCall

            self._calls += 1
            if self._calls == 1:
                return LLMResponse(content="", tool_calls=[ToolCall(id="c1", name="echo", input={"text": "hola"})])
            return LLMResponse(content="listo")

    def core_factory() -> JarvisCore:
        db_path = tmp_path / f"jarvis_{id(object())}.db"
        init_db(db_path)
        context = ConversationContext(db_path)
        return JarvisCore(_ToolCallingProvider(), context, tools={"echo": _EchoTool()})

    runtime = AgentRuntime(core_factory, EventBus())
    task = runtime.create_task("usa echo con hola")

    result = await runtime.run_task(task)

    assert result.status == TaskStatus.COMPLETED
    assert len(result.tool_calls) == 1
    assert result.tool_calls[0].tool == "echo"
    assert result.tool_calls[0].success is True
