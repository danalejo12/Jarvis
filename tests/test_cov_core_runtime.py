"""Cobertura de ramas residuales de app/agent/runtime.py con un core falso."""
from __future__ import annotations

import asyncio
import json
from typing import Any, Awaitable, Callable

from app.agent import runtime as runtime_mod
from app.agent.planner import Plan, PlanStep, PlanStepStatus
from app.agent.recovery import RecoveryAction, RecoveryDecision
from app.agent.runtime import AgentRuntime
from app.agent.task import Task, TaskStatus, ToolCallRecord
from app.agent.verification import VerificationResult
from app.application.events import EventBus


class _FakeCore:
    """Duck-type de JarvisCore: solo `think` + los cuatro hooks."""

    def __init__(self, script: Callable[["_FakeCore", str], Awaitable[str]]) -> None:
        self._script = script
        self.on_tool_start = None
        self.on_tool_finished = None
        self.on_confirmation_pending = None
        self.on_confirmation_resolved = None

    async def think(self, text: str) -> str:
        return await self._script(self, text)


def _runtime(script, **kw: Any) -> AgentRuntime:
    return AgentRuntime(lambda: _FakeCore(script), EventBus(), **kw)


async def _ok(core: _FakeCore, text: str) -> str:
    return "hecho"


def _plan(*steps: PlanStep) -> Plan:
    return Plan(goal="g", steps=list(steps))


# ---------------------------------------------------------------- cancel_task
async def test_cancel_task_corriendo_sin_task_registrada() -> None:
    rt = _runtime(_ok)
    bloqueo = asyncio.create_task(asyncio.sleep(10))
    rt._running["fantasma"] = bloqueo
    assert rt.cancel_task("fantasma") is True
    await asyncio.sleep(0)
    assert bloqueo.cancelled()


# ---------------------------------------------------------------- run_task sin plan
async def test_run_task_crea_plan_si_falta() -> None:
    rt = _runtime(_ok)
    task = Task(description="saluda")
    assert task.plan is None
    await rt.run_task(task)
    assert task.plan is not None
    assert task.status is TaskStatus.COMPLETED


# ---------------------------------------------------------------- provide_input sin paso actual
def test_provide_input_sin_paso_en_curso() -> None:
    rt = _runtime(_ok)
    task = Task(description="x", status=TaskStatus.WAITING_INPUT, plan=_plan(PlanStep("a", "b")))
    rt._tasks[task.task_id] = task
    assert rt.provide_input(task.task_id, "hola") is False


# ---------------------------------------------------------------- current_task None
async def test_run_guarded_sin_current_task(monkeypatch: Any) -> None:
    rt = _runtime(_ok)
    monkeypatch.setattr(runtime_mod.asyncio, "current_task", lambda: None)
    task = Task(description="x", plan=_plan(PlanStep("a", "b")))
    rt._tasks[task.task_id] = task
    await rt._run_guarded(task)
    assert task.status is TaskStatus.COMPLETED
    assert task.task_id not in rt._running


# ---------------------------------------------------------------- verificación fallida
class _VerifFalla:
    def applies_to(self, plan: Plan) -> bool:
        return True

    def verify(self, task: Task) -> VerificationResult:
        return VerificationResult(verified=False, reason="sin evidencia real")


async def test_verificacion_no_superada_marca_failed() -> None:
    rt = _runtime(_ok, verification_engine=_VerifFalla())
    task = Task(description="x", plan=_plan(PlanStep("a", "b")))
    await rt.run_task(task)
    assert task.status is TaskStatus.FAILED
    assert task.errors[-1] == "sin evidencia real"
    assert task.verification == {"verified": False, "reason": "sin evidencia real", "evidence": {}}


# ---------------------------------------------------------------- core_factory falla
async def test_core_factory_que_falla_reintenta_y_aborta() -> None:
    llamadas = {"n": 0}

    def _factory():
        llamadas["n"] += 1
        raise RuntimeError(f"config rota {llamadas['n']}")

    rt = AgentRuntime(_factory, EventBus(), max_retries=2, loop_detection_threshold=5)
    task = Task(description="x", plan=_plan(PlanStep("a", "b")))
    await rt.run_task(task)
    assert llamadas["n"] == 2
    assert task.status is TaskStatus.FAILED
    assert task.plan.steps[0].status is PlanStepStatus.FAILED
    assert "No se pudo preparar el entorno" in task.plan.steps[0].error


# ---------------------------------------------------------------- retest sin paso de corrección
async def _retest_falla(core: _FakeCore, text: str) -> str:
    return "tests corridos"


async def test_retest_sin_dependencias_aborta() -> None:
    rt = _runtime(_retest_falla)
    retest = PlanStep(runtime_mod._RETEST_STEP_TITLE, "re-correr")
    task = Task(description="x", plan=_plan(retest))
    task.test_results.append({"success": False, "passed": 0, "failed": 2})
    await rt.run_task(task)
    assert task.status is TaskStatus.FAILED
    assert retest.error == "No se encontró el paso de corrección asociado al re-test."


# ---------------------------------------------------------------- REPLAN
class _RecoveryReplanUnaVez:
    def __init__(self) -> None:
        self.calls = 0

    def decide(self, failed_step: PlanStep, analyses: list) -> RecoveryDecision:
        self.calls += 1
        if self.calls == 1:
            return RecoveryDecision(
                action=RecoveryAction.REPLAN,
                reason="investigar",
                investigation_steps=[PlanStep("Investigar", "mirar logs")],
            )
        return RecoveryDecision(action=RecoveryAction.ABORT, reason="basta")


async def test_replan_inserta_pasos_de_investigacion() -> None:
    recovery = _RecoveryReplanUnaVez()
    rt = _runtime(_retest_falla, recovery_engine=recovery)
    fix = PlanStep("Corregir", "arreglar")
    retest = PlanStep(runtime_mod._RETEST_STEP_TITLE, "re-correr", dependencies=[fix.id])
    task = Task(description="x", plan=_plan(fix, retest))
    task.test_results.append({"success": False, "passed": 0, "failed": 1})
    await rt.run_task(task)
    titulos = [s.title for s in task.plan.steps]
    assert "Investigar" in titulos
    assert titulos.index("Investigar") < titulos.index("Corregir")
    assert task.recoveries[0]["action"] == "replan"
    assert task.status is TaskStatus.FAILED  # la 2ª decisión aborta


# ---------------------------------------------------------------- hooks
def _task_con_hooks(rt: AgentRuntime) -> tuple[Task, _FakeCore]:
    task = Task(description="x", plan=_plan(PlanStep("a", "b")))
    core = _FakeCore(_ok)
    rt._wire_hooks(core, task)  # type: ignore[arg-type]
    return task, core


async def test_tool_finished_sin_registro_y_con_mismatch() -> None:
    rt = _runtime(_ok)
    task, core = _task_con_hooks(rt)
    # Sin ningún registro coincidente: recorre todo sin romper.
    await core.on_tool_finished("fantasma", True, "r")
    assert task.tool_calls == []
    # Un registro de otra tool (mismatch) antes que el correcto.
    await core.on_tool_start("escribir_archivo", {"ruta": "a.txt"})
    await core.on_tool_start("otra", {})
    await core.on_tool_finished("escribir_archivo", True, "ok")
    assert task.files_changed == ["a.txt"]
    # Misma ruta otra vez -> no se duplica; sin ruta -> no se agrega.
    await core.on_tool_start("escribir_archivo", {"ruta": "a.txt"})
    await core.on_tool_finished("escribir_archivo", True, "ok2")
    await core.on_tool_start("escribir_archivo", {})
    await core.on_tool_finished("escribir_archivo", True, "ok3")
    assert task.files_changed == ["a.txt"]


async def test_record_test_result_json_invalido_y_forma_inesperada() -> None:
    rt = _runtime(_ok)
    task = Task(description="x")
    rt._record_test_result(task, ToolCallRecord(tool="ejecutar_tests", parameters={"operacion": "run"}, result="no-json"))
    rt._record_test_result(
        task, ToolCallRecord(tool="ejecutar_tests", parameters={"operacion": "run"}, result=json.dumps([1, 2]))
    )
    rt._record_test_result(
        task, ToolCallRecord(tool="ejecutar_tests", parameters={"operacion": "run"}, result=json.dumps({"passed": 1}))
    )
    assert task.test_results == []


def test_detect_loop_ignora_no_terminados_y_errores_distintos() -> None:
    rt = _runtime(_ok, loop_detection_threshold=2)
    task = Task(description="x")
    task.tool_calls = [ToolCallRecord(tool="t"), ToolCallRecord(tool="t")]  # sin finished_at
    task.errors = ["e1", "e2"]
    assert rt._detect_loop(task) is None


def test_sync_pending_steps_sin_plan() -> None:
    rt = _runtime(_ok)
    task = Task(description="x")
    task.pending_steps = ["viejo"]
    rt._sync_pending_steps(task)
    assert task.pending_steps == ["viejo"]


def test_save_tolera_oserror() -> None:
    class _StoreRoto:
        def save(self, task: Task) -> None:
            raise OSError("disco lleno")

    rt = AgentRuntime(lambda: _FakeCore(_ok), EventBus(), _StoreRoto())  # type: ignore[arg-type]
    rt._save(Task(description="x"))  # no propaga


async def test_plan_con_paso_bloqueado_termina_failed() -> None:
    rt = _runtime(_ok)
    bloqueado = PlanStep("b", "nunca", dependencies=["no-existe"])
    task = Task(description="x", plan=_plan(bloqueado))
    await rt.run_task(task)
    assert task.status is TaskStatus.FAILED
    assert bloqueado.status is PlanStepStatus.BLOCKED
    assert "quedaron pasos bloqueados" in task.errors[-1]


class _RecoveryRetryUnaVez:
    def __init__(self) -> None:
        self.calls = 0

    def decide(self, failed_step: PlanStep, analyses: list) -> RecoveryDecision:
        self.calls += 1
        if self.calls == 1:
            return RecoveryDecision(action=RecoveryAction.RETRY, reason="reintentar")
        return RecoveryDecision(action=RecoveryAction.ABORT, reason="basta")


async def test_retry_reabre_pasos_sin_tocar_descripcion() -> None:
    rt = _runtime(_retest_falla, recovery_engine=_RecoveryRetryUnaVez())
    fix = PlanStep("Corregir", "arreglar")
    retest = PlanStep(runtime_mod._RETEST_STEP_TITLE, "re-correr", dependencies=[fix.id])
    task = Task(description="x", plan=_plan(fix, retest))
    task.test_results.append({"success": False, "passed": 0, "failed": 1})
    await rt.run_task(task)
    assert [r["action"] for r in task.recoveries] == ["retry", "abort"]
    assert fix.description == "arreglar"
    assert fix.attempts == 2  # se volvió a correr tras el RETRY
    assert [s.title for s in task.plan.steps] == ["Corregir", runtime_mod._RETEST_STEP_TITLE]
