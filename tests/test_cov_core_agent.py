"""Cobertura de ramas residuales de error_analyzer, planner y recovery."""
from __future__ import annotations

import json

from app.agent.error_analyzer import ErrorAnalysis, ErrorAnalyzer
from app.agent.planner import Plan, PlanStep, PlanStepStatus
from app.agent.recovery import RecoveryAction, RecoveryEngine


def test_to_dict_de_error_analysis() -> None:
    a = ErrorAnalysis(error_type="x", message="m", root_cause=None, confidence="low")
    d = a.to_dict()
    assert d["error_type"] == "x" and d["confidence"] == "low"
    assert d["affected_tests"] == []


def test_reglas_file_not_found_y_type_error() -> None:
    ea = ErrorAnalyzer()
    assert ea.classify_message("FileNotFoundError: [Errno 2] foo.txt").error_type == "file_not_found"
    assert ea.classify_message("TypeError: unsupported operand").error_type == "type_error"


def test_agrupa_fallas_repetidas_sin_duplicar() -> None:
    ea = ErrorAnalyzer()
    msg = "TypeError: bad operand"
    res = ea.analyze_test_result(
        {
            "success": False,
            "failures": [
                {"message": msg, "file": "a.py", "test": "t1"},
                {"message": msg, "file": "a.py", "test": "t1"},  # duplicado: no agrega nada
                {"message": "TypeError: otro", "file": "b.py", "test": "t2"},
                {"message": msg},  # sin archivo ni test
            ],
        }
    )
    assert len(res) == 1
    grupo = res[0]
    assert grupo.affected_files == ["a.py", "b.py"]
    assert grupo.affected_tests == ["t1", "t2"]
    assert grupo.evidence.count(msg) == 1 and "TypeError: otro" in grupo.evidence


def test_analyze_tool_call_result_exito_devuelve_vacio() -> None:
    ea = ErrorAnalyzer()
    assert ea.analyze_tool_call_result("otra_tool", json.dumps({"success": True})) == []
    assert ea.analyze_tool_call_result("otra_tool", json.dumps([1])) == []


def test_next_ready_step_varios_listos_devuelve_el_primero() -> None:
    a, b = PlanStep("a", "a"), PlanStep("b", "b")
    plan = Plan(goal="g", steps=[a, b])
    assert plan.next_ready_step() is a
    assert b.status is PlanStepStatus.READY


def test_fix_instruction_sin_tests_afectados() -> None:
    engine = RecoveryEngine()
    analysis = ErrorAnalysis(
        error_type="type_error",
        message="TypeError",
        root_cause="tipo incorrecto",
        confidence="high",
        affected_files=["a.py"],
        suggested_fix="castear",
    )
    sin_archivos = ErrorAnalysis(
        error_type="name_error", message="NameError", root_cause=None, confidence="high"
    )
    decision = engine.decide(PlanStep("fix", "fix"), [analysis, sin_archivos])
    assert decision.action is RecoveryAction.FIX
    assert "Archivos afectados: a.py" in decision.instruction
    assert "Tests afectados" not in decision.instruction
    assert "2. [name_error] NameError" in decision.instruction
    assert decision.instruction.count("Archivos afectados") == 1
