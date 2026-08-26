from __future__ import annotations

import asyncio
from typing import Any

from app.agent.runtime import AgentRuntime
from app.agent.task import TaskStatus
from app.ai.context import ConversationContext
from app.ai.jarvis_core import JarvisCore
from app.application.events import Event, EventBus
from app.database.db import init_db
from app.interfaces.llm_provider import LLMProvider, LLMResponse, Message, ToolCall
from app.tools.ask_user import AskUserTool


class _AskThenAnswerProvider(LLMProvider):
    """Simula un LLM real que primero necesita preguntarle algo al usuario
    y, una vez que `AgentRuntime` le devuelve la respuesta real inyectada
    en la instrucción, termina el turno con texto normal."""

    def __init__(self, pregunta: str = "¿Qué nombre quieres utilizar?") -> None:
        self._awaiting_tool_result = False
        self._asked = False
        self._pregunta = pregunta

    async def generate(self, messages: list[Message], tools: list[dict[str, Any]] | None = None) -> LLMResponse:
        if self._awaiting_tool_result:
            self._awaiting_tool_result = False
            return LLMResponse(content="Listo, la pregunta ya se registró.")
        instruccion = messages[-1].content if messages else ""
        if "Esta es su respuesta real" in instruccion:
            return LLMResponse(content="Gracias, listo.")
        if not self._asked:
            self._asked = True
            self._awaiting_tool_result = True
            return LLMResponse(
                content="",
                tool_calls=[ToolCall(id="q", name="preguntar_usuario", input={"pregunta": self._pregunta})],
            )
        return LLMResponse(content="Listo.")


def _core_factory(provider: LLMProvider):
    def _factory() -> JarvisCore:
        import tempfile
        from pathlib import Path

        db_path = Path(tempfile.mkdtemp()) / "jarvis.db"
        init_db(db_path)
        context = ConversationContext(db_path)
        return JarvisCore(provider, context, tools={"preguntar_usuario": AskUserTool()})

    return _factory


def _events_of(bus: EventBus) -> list[Event]:
    seen: list[Event] = []
    bus.subscribe("*", seen.append)
    return seen


async def _wait_for_status(runtime: AgentRuntime, task_id: str, status: TaskStatus, *, tries: int = 100) -> None:
    for _ in range(tries):
        task = runtime.get_task(task_id)
        if task is not None and task.status == status:
            return
        await asyncio.sleep(0.02)
    raise AssertionError(f"La tarea nunca llegó a {status}")


async def test_task_pauses_at_waiting_input_when_the_tool_is_called():
    provider = _AskThenAnswerProvider()
    bus = EventBus()
    seen = _events_of(bus)
    runtime = AgentRuntime(_core_factory(provider), bus)
    task = runtime.create_task("Necesito que me ayudes con algo")

    result = await runtime.run_task(task)

    assert result.status == TaskStatus.WAITING_INPUT
    assert result.pending_question == "¿Qué nombre quieres utilizar?"
    assert any(e.type == "task.waiting_input" for e in seen)


async def test_task_is_not_in_running_registry_while_waiting():
    """Confirma que _run_guarded se sacó a sí misma de self._running al
    pausar — no queda "corriendo" nada de verdad mientras se espera."""
    provider = _AskThenAnswerProvider()
    runtime = AgentRuntime(_core_factory(provider), EventBus())
    task = runtime.create_task("x")

    await runtime.run_task(task)

    assert task.task_id not in runtime._running


async def test_provide_input_resumes_and_completes_the_task():
    provider = _AskThenAnswerProvider()
    bus = EventBus()
    seen = _events_of(bus)
    runtime = AgentRuntime(_core_factory(provider), bus)
    task = runtime.create_task("Necesito que me ayudes con algo")
    await runtime.run_task(task)
    assert task.status == TaskStatus.WAITING_INPUT

    accepted = runtime.provide_input(task.task_id, "Orion")
    assert accepted is True

    await _wait_for_status(runtime, task.task_id, TaskStatus.COMPLETED)

    resumed = runtime.get_task(task.task_id)
    assert resumed.pending_question is None
    assert any(e.type == "task.input_received" for e in seen)


async def test_provide_input_returns_false_for_unknown_task():
    runtime = AgentRuntime(_core_factory(_AskThenAnswerProvider()), EventBus())

    assert runtime.provide_input("no-existe", "Orion") is False


async def test_provide_input_returns_false_when_task_is_not_waiting():
    provider = _AskThenAnswerProvider()
    runtime = AgentRuntime(_core_factory(provider), EventBus())
    task = runtime.create_task("x")

    assert runtime.provide_input(task.task_id, "Orion") is False  # todavía ni arrancó


async def test_provide_input_rejects_blank_answer():
    provider = _AskThenAnswerProvider()
    runtime = AgentRuntime(_core_factory(provider), EventBus())
    task = runtime.create_task("x")
    await runtime.run_task(task)
    assert task.status == TaskStatus.WAITING_INPUT

    assert runtime.provide_input(task.task_id, "   ") is False
    assert task.status == TaskStatus.WAITING_INPUT  # no se movió de estado


async def test_cancel_task_while_waiting_input_cancels_without_a_live_coroutine():
    provider = _AskThenAnswerProvider()
    bus = EventBus()
    seen = _events_of(bus)
    runtime = AgentRuntime(_core_factory(provider), bus)
    task = runtime.create_task("x")
    await runtime.run_task(task)
    assert task.status == TaskStatus.WAITING_INPUT

    cancelled = runtime.cancel_task(task.task_id)

    assert cancelled is True
    assert task.status == TaskStatus.CANCELLED
    assert task.pending_question is None
    assert any(e.type == "task.cancelled" for e in seen)


async def test_provide_input_after_cancellation_is_rejected():
    provider = _AskThenAnswerProvider()
    runtime = AgentRuntime(_core_factory(provider), EventBus())
    task = runtime.create_task("x")
    await runtime.run_task(task)
    runtime.cancel_task(task.task_id)

    assert runtime.provide_input(task.task_id, "Orion") is False
