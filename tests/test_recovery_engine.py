from __future__ import annotations

from app.agent.error_analyzer import ErrorAnalysis
from app.agent.planner import PlanStep
from app.agent.recovery import RecoveryAction, RecoveryEngine


def _step(**overrides) -> PlanStep:
    defaults = dict(title="Aplicar correcciones", description="corregir")
    defaults.update(overrides)
    return PlanStep(**defaults)


def _analysis(**overrides) -> ErrorAnalysis:
    defaults = dict(
        error_type="import_error", message="ModuleNotFoundError: No module named 'jwt'",
        root_cause="Dependencia faltante: 'jwt'.", confidence="high",
        affected_files=["app.py"], recoverable=True,
    )
    defaults.update(overrides)
    return ErrorAnalysis(**defaults)


# --- retry --------------------------------------------------------------


def test_no_evidence_yields_retry():
    engine = RecoveryEngine()

    decision = engine.decide(_step(), [])

    assert decision.action == RecoveryAction.RETRY


# --- fix ------------------------------------------------------------------


def test_high_confidence_single_analysis_yields_fix():
    engine = RecoveryEngine()

    decision = engine.decide(_step(), [_analysis()])

    assert decision.action == RecoveryAction.FIX
    assert decision.instruction is not None
    assert "jwt" in decision.instruction
    assert "app.py" in decision.instruction


def test_fix_instruction_includes_every_analysis():
    engine = RecoveryEngine()
    analyses = [
        _analysis(error_type="import_error", root_cause="falta 'jwt'", affected_files=["a.py"]),
        _analysis(error_type="name_error", root_cause="falta 'foo'", affected_files=["b.py"], confidence="high"),
    ]

    decision = engine.decide(_step(), analyses)

    assert decision.action == RecoveryAction.FIX
    assert "a.py" in decision.instruction
    assert "b.py" in decision.instruction


def test_mixed_confidence_still_yields_fix_if_at_least_one_is_confident_enough():
    engine = RecoveryEngine()
    analyses = [_analysis(confidence="high"), _analysis(confidence="low", error_type="unknown", root_cause=None)]

    decision = engine.decide(_step(), analyses)

    assert decision.action == RecoveryAction.FIX


# --- replan (baja confianza) -------------------------------------------------


def test_all_low_confidence_yields_replan_with_investigation_steps():
    engine = RecoveryEngine()
    analyses = [_analysis(confidence="low", root_cause=None, error_type="unknown")]

    decision = engine.decide(_step(), analyses)

    assert decision.action == RecoveryAction.REPLAN
    assert len(decision.investigation_steps) == 1
    assert decision.investigation_steps[0].description  # instrucción real, no vacía


def test_replan_creates_one_investigation_step_per_low_confidence_analysis():
    engine = RecoveryEngine()
    analyses = [
        _analysis(confidence="low", root_cause=None, error_type="unknown", message="a"),
        _analysis(confidence="low", root_cause=None, error_type="unknown", message="b"),
    ]

    decision = engine.decide(_step(), analyses)

    assert len(decision.investigation_steps) == 2


# --- ask_confirmation (cambios amplios) ---------------------------------------


def test_wide_reaching_change_yields_ask_confirmation():
    engine = RecoveryEngine(wide_change_file_threshold=2)
    analyses = [_analysis(affected_files=["a.py", "b.py", "c.py"])]

    decision = engine.decide(_step(), analyses)

    assert decision.action == RecoveryAction.ASK_CONFIRMATION


def test_change_within_threshold_does_not_ask_confirmation():
    engine = RecoveryEngine(wide_change_file_threshold=5)
    analyses = [_analysis(affected_files=["a.py", "b.py", "c.py"])]

    decision = engine.decide(_step(), analyses)

    assert decision.action == RecoveryAction.FIX


# --- abort ------------------------------------------------------------------


def test_unrecoverable_analysis_yields_abort():
    engine = RecoveryEngine()
    analyses = [_analysis(recoverable=False, error_type="timeout")]

    decision = engine.decide(_step(), analyses)

    assert decision.action == RecoveryAction.ABORT


def test_max_recovery_attempts_yields_abort():
    engine = RecoveryEngine(max_recovery_attempts=2)
    paso = _step(attempts=2)

    decision = engine.decide(paso, [_analysis()])

    assert decision.action == RecoveryAction.ABORT
    assert "límite" in decision.reason.lower()


def test_attempts_below_limit_does_not_abort():
    engine = RecoveryEngine(max_recovery_attempts=3)
    paso = _step(attempts=1)

    decision = engine.decide(paso, [_analysis()])

    assert decision.action != RecoveryAction.ABORT


def test_max_retries_is_checked_before_anything_else():
    """El límite de intentos manda incluso si hay evidencia clara — nunca
    reintenta indefinidamente solo porque el análisis sea confiable."""
    engine = RecoveryEngine(max_recovery_attempts=1)
    paso = _step(attempts=1)

    decision = engine.decide(paso, [_analysis(confidence="high")])

    assert decision.action == RecoveryAction.ABORT
