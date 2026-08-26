from __future__ import annotations

from datetime import datetime, timezone

from app.agent.planner import Plan, PlanStep, PlanStepStatus
from app.agent.task import Task, TaskStatus, ToolCallRecord


def test_task_defaults_to_pending_with_a_generated_id():
    task = Task(description="Implementar autenticación")

    assert task.status == TaskStatus.PENDING
    assert task.task_id
    assert task.tool_calls == []
    assert task.errors == []
    assert task.files_changed == []
    assert task.test_results == []
    assert task.model_usage == {}
    assert task.cancellation_requested is False


def test_two_tasks_get_different_ids():
    a = Task(description="a")
    b = Task(description="b")

    assert a.task_id != b.task_id


def test_touch_sets_updated_at():
    task = Task(description="x")
    assert task.updated_at is None

    task.touch()

    assert task.updated_at is not None


def test_tool_call_record_round_trips_through_dict():
    record = ToolCallRecord(
        tool="escribir_archivo",
        parameters={"ruta": "x.txt", "contenido": "hola"},
        success=True,
        result="Se escribieron 4 caracteres en 'x.txt'.",
        started_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        finished_at=datetime(2026, 1, 1, 0, 0, 5, tzinfo=timezone.utc),
    )

    restored = ToolCallRecord.from_dict(record.to_dict())

    assert restored == record


def test_tool_call_record_handles_missing_finished_at():
    record = ToolCallRecord(tool="leer_archivo", parameters={"ruta": "a.txt"})

    restored = ToolCallRecord.from_dict(record.to_dict())

    assert restored.finished_at is None


def test_task_round_trips_through_dict_including_tool_calls():
    task = Task(description="Corregir bug de login")
    task.status = TaskStatus.EXECUTING
    task.plan = Plan(
        goal="Corregir bug de login",
        steps=[
            PlanStep(title="Leer código", description="Leer código", status=PlanStepStatus.COMPLETED),
            PlanStep(title="Reproducir el bug", description="Reproducir el bug", status=PlanStepStatus.RUNNING),
            PlanStep(title="Corregir", description="Corregir"),
        ],
    )
    task.current_step = "Reproducir el bug"
    task.completed_steps = ["Leer código"]
    task.pending_steps = ["Corregir"]
    task.iterations = 2
    task.tool_calls.append(ToolCallRecord(tool="leer_archivo", parameters={"ruta": "auth.py"}, success=True))
    task.errors.append("AssertionError en test_login")
    task.files_changed.append("auth.py")
    task.test_results.append({"success": False, "passed": 3, "failed": 1})
    task.recoveries.append({"action": "fix", "reason": "causa raíz identificada"})
    task.verification = {"verified": False, "reason": "TESTED: NO"}
    task.cancellation_requested = True
    task.touch()

    restored = Task.from_dict(task.to_dict())

    assert restored.task_id == task.task_id
    assert restored.description == task.description
    assert restored.status == TaskStatus.EXECUTING
    assert restored.plan == task.plan
    assert restored.current_step == task.current_step
    assert restored.completed_steps == task.completed_steps
    assert restored.pending_steps == task.pending_steps
    assert restored.iterations == 2
    assert len(restored.tool_calls) == 1
    assert restored.tool_calls[0].tool == "leer_archivo"
    assert restored.errors == task.errors
    assert restored.files_changed == task.files_changed
    assert restored.test_results == task.test_results
    assert restored.recoveries == task.recoveries
    assert restored.verification == task.verification
    assert restored.cancellation_requested is True
    assert restored.updated_at == task.updated_at


def test_task_with_no_plan_round_trips_as_none():
    task = Task(description="Decime qué hora es")

    restored = Task.from_dict(task.to_dict())

    assert restored.plan is None


def test_from_dict_migrates_old_list_format_plan_to_none():
    """Cualquier Task persistida antes de la fase de Autonomous Engineering
    Loop tiene `plan` como una lista (nunca poblada de verdad por código
    real) — debe caer a `None`, no romper `from_dict`."""
    task = Task(description="tarea vieja")
    data = task.to_dict()
    data["plan"] = ["Leer código", "Reproducir el bug", "Corregir"]

    restored = Task.from_dict(data)

    assert restored.plan is None


def test_from_dict_migrates_default_empty_list_plan_to_none():
    task = Task(description="tarea vieja sin plan poblado")
    data = task.to_dict()
    data["plan"] = []

    restored = Task.from_dict(data)

    assert restored.plan is None


def test_task_defaults_include_recoveries_and_verification():
    task = Task(description="x")

    assert task.recoveries == []
    assert task.verification is None
    assert task.plan is None
