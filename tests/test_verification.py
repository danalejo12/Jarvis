from __future__ import annotations

from app.agent.planner import Plan, PlanStep, Planner
from app.agent.task import Task
from app.agent.verification import VerificationEngine


def _task_with_test_results(*results: dict) -> Task:
    task = Task(description="corregir errores")
    task.test_results = list(results)
    return task


# --- applies_to ----------------------------------------------------------


def test_applies_to_debug_fix_verify_plan():
    engine = VerificationEngine()
    plan = Planner().create_plan("Corrige los errores de mi proyecto")

    assert engine.applies_to(plan) is True


def test_does_not_apply_to_generic_single_step_plan():
    engine = VerificationEngine()
    plan = Planner().create_plan("Decime qué hora es")

    assert engine.applies_to(plan) is False


def test_applies_to_a_plan_without_any_verify_step():
    engine = VerificationEngine()
    plan = Plan(goal="x", steps=[PlanStep(title="Hacer algo", description="x")])

    assert engine.applies_to(plan) is False


# --- completed cuando pasa ---------------------------------------------------


def test_verified_when_all_real_tests_pass():
    engine = VerificationEngine()
    task = _task_with_test_results({"success": True, "passed": 38, "failed": 0, "skipped": 0})

    result = engine.verify(task)

    assert result.verified is True
    assert "38" in result.reason


def test_verified_uses_the_latest_test_result_when_there_are_several():
    engine = VerificationEngine()
    task = _task_with_test_results(
        {"success": False, "passed": 3, "failed": 2},
        {"success": True, "passed": 5, "failed": 0},
    )

    result = engine.verify(task)

    assert result.verified is True


# --- no completed cuando falla ------------------------------------------------


def test_not_verified_when_tests_are_still_failing():
    engine = VerificationEngine()
    task = _task_with_test_results({"success": False, "passed": 40, "failed": 2})

    result = engine.verify(task)

    assert result.verified is False
    assert result.evidence["failed"] == 2


def test_not_verified_reports_failed_count_when_success_is_true_but_failed_is_nonzero():
    """Caso defensivo (no debería pasar con TestRunnerTool real, pero
    verifica que el chequeo de `failed` también funcione solo)."""
    engine = VerificationEngine()
    task = _task_with_test_results({"success": True, "passed": 40, "failed": 2})

    result = engine.verify(task)

    assert result.verified is False
    assert "2" in result.reason


def test_not_verified_when_success_is_false_even_with_zero_failed_reported():
    """Caso raro (ej. parse_status parcial) pero real: no confiar solo en
    `failed==0` si `success` no lo confirma."""
    engine = VerificationEngine()
    task = _task_with_test_results({"success": False, "passed": None, "failed": None})

    result = engine.verify(task)

    assert result.verified is False


def test_not_verified_when_nothing_actually_passed():
    engine = VerificationEngine()
    task = _task_with_test_results({"success": True, "passed": 0, "failed": 0})

    result = engine.verify(task)

    assert result.verified is False


# --- no completed sin tests ---------------------------------------------------


def test_not_verified_without_any_test_results():
    engine = VerificationEngine()
    task = Task(description="corregir errores")  # test_results vacío por defecto

    result = engine.verify(task)

    assert result.verified is False
    assert "TESTED: NO" in result.reason or "tests reales" in result.reason


def test_not_verified_reports_honest_reason_without_fabricating_evidence():
    engine = VerificationEngine()
    task = Task(description="corregir errores")

    result = engine.verify(task)

    assert result.evidence == {}


# --- timeout / cancelación: nunca "verified" sin evidencia real --------------


def test_a_task_with_no_test_results_is_never_verified_even_if_marked_failed():
    engine = VerificationEngine()
    task = Task(description="x")
    task.errors.append("La tarea superó el timeout de 300.0s.")

    result = engine.verify(task)

    assert result.verified is False
