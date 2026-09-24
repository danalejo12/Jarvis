from __future__ import annotations

import asyncio
from typing import Any

import pytest

from app.agent.task import Task, TaskStatus
from app.agents.base import AgentResult, AgentStatus
from app.agents.engine import RuntimeAgent
from app.agents.specs import AgentSpec


class _FakeRuntime:
    """Mínimo duck-type de `AgentRuntime`: `create_task` + `run_task`."""

    def __init__(self, outcome: Task, *, slow: bool = False) -> None:
        self._outcome = outcome
        self._slow = slow
        self.created: list[str] = []
        self.runs = 0

    def create_task(self, task: str):
        self.created.append(task)
        return self._outcome

    async def run_task(self, task_obj: Task) -> Task:
        self.runs += 1
        if self._slow:
            await asyncio.sleep(10)
        return self._outcome


def _espec() -> AgentSpec:
    return AgentSpec(
        id="runtime_test",
        name="RuntimeTest",
        description="Agente que ejecuta sobre el runtime real.",
        system_prompt="test",
        tool_names=frozenset({"leer_archivo"}),
    )


def _agent(runtime: _FakeRuntime) -> RuntimeAgent:
    factory_calls: list[Any] = []

    def factory(agente: RuntimeAgent) -> Any:
        factory_calls.append(agente)
        return runtime

    agente = RuntimeAgent(_espec(), runtime_factory=factory)
    agente._factory_calls = factory_calls  # type: ignore[attr-defined]
    return agente


def _task(status: TaskStatus, **campos: Any) -> Task:
    return Task(description="tarea", status=status, **campos)


async def test_runtime_completado_con_evidencia() -> None:
    runtime = _FakeRuntime(
        _task(
            TaskStatus.COMPLETED,
            files_changed=["app/x.py", "tests/test_x.py"],
            test_results=[{"ok": True}],
            verification={"resumen": "3 pasos verificados"},
        )
    )
    agente = _agent(runtime)
    r = await agente.execute("mover a python 3.12")
    assert r.status is AgentStatus.COMPLETED
    assert r.evidence == ("app/x.py", "tests/test_x.py", "tests_ok=1")
    assert "Verificado" in r.output
    assert r.duration_seconds is not None and r.duration_seconds >= 0
    assert runtime.created == ["mover a python 3.12"]
    assert runtime.runs == 1
    # la fábrica es lazy y recibió al propio agente (para poder filtrar tools)
    assert len(agente._factory_calls) == 1  # type: ignore[attr-defined]
    assert agente._factory_calls[0] is agente  # type: ignore[attr-defined]


async def test_runtime_fallido_reporta_errores() -> None:
    runtime = _FakeRuntime(_task(TaskStatus.FAILED, errors=["boom", "crashed"]))
    r = await _agent(runtime).execute("tarea fallida")
    assert r.status is AgentStatus.FAILED
    assert r.error == "boom\ncrashed"
    assert r.evidence == ()


async def test_runtime_cancelado_se_mapea() -> None:
    runtime = _FakeRuntime(_task(TaskStatus.CANCELLED))
    r = await _agent(runtime).execute("tarea")
    assert r.status is AgentStatus.CANCELLED


async def test_runtime_lento_excede_timeout() -> None:
    runtime = _FakeRuntime(_task(TaskStatus.COMPLETED), slow=True)
    r = await _agent(runtime).execute("tarea lenta", timeout_seconds=0.05)
    assert r.status is AgentStatus.TIMEOUT
    assert "límite" in (r.error or "")
    assert r.evidence == ()


async def test_result_to_dict_es_serializable() -> None:
    runtime = _FakeRuntime(_task(TaskStatus.COMPLETED, files_changed=["a.py"]))
    r: AgentResult = await _agent(runtime).execute("tarea")
    d = r.to_dict()
    assert d["status"] == "completed"
    assert d["evidence"] == ["a.py"]
    assert d["started_at"] is not None
    assert d["duration_seconds"] is not None