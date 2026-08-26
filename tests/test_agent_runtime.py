from __future__ import annotations

import asyncio
from typing import Any

import pytest

from app.agent.runtime import AgentRuntime
from app.agent.store import TaskStore
from app.agent.task import TaskStatus
from app.ai.context import ConversationContext
from app.ai.jarvis_core import JarvisCore
from app.application.events import Event, EventBus
from app.database.db import init_db
from app.interfaces.llm_provider import LLMProvider, LLMResponse, Message, ToolCall
from app.interfaces.tool import RiskLevel, Tool, ToolResult


class _StubProvider(LLMProvider):
    def __init__(self, text: str = "Listo.") -> None:
        self._text = text

    async def generate(self, messages: list[Message], tools: list[dict[str, Any]] | None = None) -> LLMResponse:
        return LLMResponse(content=self._text)


class _AlwaysFailingProvider(LLMProvider):
    def __init__(self) -> None:
        self.calls = 0

    async def generate(self, messages: list[Message], tools: list[dict[str, Any]] | None = None) -> LLMResponse:
        self.calls += 1
        raise RuntimeError("el proveedor está caído")


class _HangingProvider(LLMProvider):
    async def generate(self, messages: list[Message], tools: list[dict[str, Any]] | None = None) -> LLMResponse:
        await asyncio.sleep(60)
        return LLMResponse(content="nunca llega")


class _RepeatingToolCallProvider(LLMProvider):
    """Siempre pide llamar a la misma tool con los mismos parámetros —
    dispara la señal de loop-detection #1."""

    async def generate(self, messages: list[Message], tools: list[dict[str, Any]] | None = None) -> LLMResponse:
        return LLMResponse(content="", tool_calls=[ToolCall(id="c", name="ping", input={"x": 1})])


class _PingTool(Tool):
    name = "ping"
    description = "Siempre devuelve lo mismo"
    risk_level = RiskLevel.SAFE
    input_schema = {"type": "object", "properties": {}}

    async def execute(self, **kwargs: Any) -> ToolResult:
        return ToolResult(success=True, output="pong")


class _WriteFileFakeTool(Tool):
    name = "escribir_archivo"
    description = "Simula escribir un archivo (para test de files_changed)"
    risk_level = RiskLevel.MEDIUM
    input_schema = {"type": "object", "properties": {"ruta": {"type": "string"}}}

    async def execute(self, **kwargs: Any) -> ToolResult:
        return ToolResult(success=True, output=f"Se escribió {kwargs['ruta']}")


class _WriteThenRespondProvider(LLMProvider):
    def __init__(self) -> None:
        self._calls = 0

    async def generate(self, messages: list[Message], tools: list[dict[str, Any]] | None = None) -> LLMResponse:
        self._calls += 1
        if self._calls == 1:
            return LLMResponse(
                content="", tool_calls=[ToolCall(id="c1", name="escribir_archivo", input={"ruta": "x.txt"})]
            )
        return LLMResponse(content="Archivo creado.")


def _core_factory(provider: LLMProvider, tools: dict[str, Tool] | None = None, permission_manager=None):
    def _factory() -> JarvisCore:
        # cada llamada arma un JarvisCore fresco con su propia base de
        # datos temporal — igual que _automation_core_factory en main.py
        import tempfile
        from pathlib import Path

        db_path = Path(tempfile.mkdtemp()) / "jarvis.db"
        init_db(db_path)
        context = ConversationContext(db_path)
        return JarvisCore(provider, context, tools=tools or {}, permission_manager=permission_manager)

    return _factory


def _events_of(bus: EventBus) -> list[Event]:
    seen: list[Event] = []
    bus.subscribe("*", seen.append)
    return seen


async def test_successful_task_completes_in_one_attempt(tmp_path):
    bus = EventBus()
    seen = _events_of(bus)
    runtime = AgentRuntime(_core_factory(_StubProvider("Tarea hecha.")), bus, TaskStore(tmp_path / "tasks"))
    task = runtime.create_task("Decime hola")

    result = await runtime.run_task(task)

    assert result.status == TaskStatus.COMPLETED
    assert result.iterations == 1
    assert result.completed_at is not None
    tipos = [e.type for e in seen]
    assert tipos[0] == "task.created"
    assert "plan.created" in tipos
    assert tipos.index("task.started") < tipos.index("task.completed")
    assert "task.completed" in tipos


async def test_task_persists_to_the_store(tmp_path):
    store = TaskStore(tmp_path / "tasks")
    runtime = AgentRuntime(_core_factory(_StubProvider()), EventBus(), store)
    task = runtime.create_task("Una tarea")

    await runtime.run_task(task)

    restored = store.load(task.task_id)
    assert restored is not None
    assert restored.status == TaskStatus.COMPLETED


async def test_real_tool_execution_populates_tool_calls_and_files_changed(tmp_path):
    bus = EventBus()
    runtime = AgentRuntime(
        _core_factory(_WriteThenRespondProvider(), tools={"escribir_archivo": _WriteFileFakeTool()}), bus
    )
    task = runtime.create_task("Escribí un archivo")

    result = await runtime.run_task(task)

    assert result.status == TaskStatus.COMPLETED
    assert len(result.tool_calls) == 1
    assert result.tool_calls[0].tool == "escribir_archivo"
    assert result.tool_calls[0].success is True
    assert result.files_changed == ["x.txt"]


async def test_provider_failure_retries_up_to_max_then_fails(tmp_path):
    provider = _AlwaysFailingProvider()
    runtime = AgentRuntime(_core_factory(provider), EventBus(), max_retries=3)
    task = runtime.create_task("Tarea condenada")

    result = await runtime.run_task(task)

    assert result.status == TaskStatus.FAILED
    assert result.iterations == 3
    assert provider.calls == 3
    assert len(result.errors) == 3


async def test_retrying_event_published_between_attempts(tmp_path):
    bus = EventBus()
    seen = _events_of(bus)
    runtime = AgentRuntime(_core_factory(_AlwaysFailingProvider()), bus, max_retries=2)
    task = runtime.create_task("x")

    await runtime.run_task(task)

    assert any(e.type == "task.retrying" for e in seen)
    assert any(e.type == "task.failed" for e in seen)


async def test_task_timeout_marks_failed_with_timeout_event(tmp_path):
    runtime = AgentRuntime(_core_factory(_HangingProvider()), EventBus(), task_timeout_seconds=0.2)
    task = runtime.create_task("Tarea que nunca responde")

    result = await runtime.run_task(task)

    assert result.status == TaskStatus.FAILED
    assert any("timeout" in e.lower() for e in result.errors)


async def test_task_timeout_publishes_timeout_event(tmp_path):
    bus = EventBus()
    seen = _events_of(bus)
    runtime = AgentRuntime(_core_factory(_HangingProvider()), bus, task_timeout_seconds=0.2)
    task = runtime.create_task("x")

    await runtime.run_task(task)

    assert any(e.type == "task.timeout" for e in seen)


async def test_cancel_task_stops_a_running_task_with_cancelled_status(tmp_path):
    bus = EventBus()
    seen = _events_of(bus)
    runtime = AgentRuntime(_core_factory(_HangingProvider()), bus)
    task = runtime.create_task("Tarea larga")

    running = asyncio.ensure_future(runtime.run_task(task))
    await asyncio.sleep(0.05)  # deja que run_task se registre en _running
    cancelled = runtime.cancel_task(task.task_id)

    with pytest.raises(asyncio.CancelledError):
        await running

    assert cancelled is True
    assert task.status == TaskStatus.CANCELLED
    assert any(e.type == "task.cancelled" for e in seen)


async def test_cancel_task_returns_false_for_unknown_task(tmp_path):
    runtime = AgentRuntime(_core_factory(_StubProvider()), EventBus())

    assert runtime.cancel_task("no-existe") is False


async def test_cancel_task_returns_false_once_task_already_finished(tmp_path):
    runtime = AgentRuntime(_core_factory(_StubProvider()), EventBus())
    task = runtime.create_task("x")
    await runtime.run_task(task)

    assert runtime.cancel_task(task.task_id) is False


async def test_loop_detection_on_repeated_identical_tool_call(tmp_path):
    bus = EventBus()
    seen = _events_of(bus)
    runtime = AgentRuntime(
        _core_factory(_RepeatingToolCallProvider(), tools={"ping": _PingTool()}),
        bus,
        max_retries=5,
        loop_detection_threshold=3,
    )
    task = runtime.create_task("Llamá a ping en loop")

    result = await runtime.run_task(task)

    assert result.status == TaskStatus.FAILED
    assert any(e.type == "task.loop_detected" for e in seen)
    # se corta ANTES de agotar los 5 reintentos configurados
    assert result.iterations < 5


async def test_loop_detection_on_repeated_identical_error(tmp_path):
    bus = EventBus()
    seen = _events_of(bus)
    runtime = AgentRuntime(
        _core_factory(_AlwaysFailingProvider()), bus, max_retries=10, loop_detection_threshold=3
    )
    task = runtime.create_task("x")

    result = await runtime.run_task(task)

    assert result.status == TaskStatus.FAILED
    assert any(e.type == "task.loop_detected" for e in seen)
    assert result.iterations < 10


async def test_get_task_and_list_tasks(tmp_path):
    runtime = AgentRuntime(_core_factory(_StubProvider()), EventBus())
    task = runtime.create_task("x")

    assert runtime.get_task(task.task_id) is task
    assert runtime.get_task("no-existe") is None
    assert runtime.list_tasks() == [task]


async def test_waiting_confirmation_status_reached_for_medium_risk_tool(tmp_path):
    from app.security.audit import AuditLogger
    from app.security.confirmation import ConsoleConfirmationProvider
    from app.security.permissions import PermissionManager

    class _SlowConfirmation:
        def __init__(self) -> None:
            self.asked = False

        async def confirm(self, message: str) -> bool:
            self.asked = True
            await asyncio.sleep(0.05)
            return True

    confirmation = _SlowConfirmation()
    permissions = PermissionManager(confirmation, AuditLogger(tmp_path / "jarvis.db"), confirm_medium_risk=True)
    init_db(tmp_path / "jarvis.db")

    bus = EventBus()
    seen = _events_of(bus)
    runtime = AgentRuntime(
        _core_factory(
            _WriteThenRespondProvider(),
            tools={"escribir_archivo": _WriteFileFakeTool()},
            permission_manager=permissions,
        ),
        bus,
    )
    task = runtime.create_task("Escribí un archivo con confirmación")

    result = await runtime.run_task(task)

    assert confirmation.asked is True
    assert result.status == TaskStatus.COMPLETED
    tipos = [e.type for e in seen]
    assert "task.confirmation_pending" in tipos
    assert "task.confirmation_resolved" in tipos
    idx_pending = tipos.index("task.confirmation_pending")
    idx_resolved = tipos.index("task.confirmation_resolved")
    assert idx_pending < idx_resolved
