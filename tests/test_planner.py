from __future__ import annotations

from app.agent.planner import Plan, PlanStep, PlanStepStatus, Planner, is_build_request, is_debug_request


# --- plan simple ---------------------------------------------------------


def test_generic_request_produces_a_single_step_plan():
    planner = Planner()

    plan = planner.create_plan("Decime qué hora es")

    assert len(plan.steps) == 1
    assert plan.steps[0].description == "Decime qué hora es"
    assert plan.steps[0].status == PlanStepStatus.PENDING


# --- plan complejo ---------------------------------------------------------


def test_debug_request_produces_the_full_inspect_test_fix_verify_plan():
    planner = Planner()

    plan = planner.create_plan("Corrige los errores de mi proyecto")

    titles = [s.title for s in plan.steps]
    assert titles == [
        "Inspeccionar repositorio",
        "Descubrir tests",
        "Ejecutar tests",
        "Analizar fallas",
        "Aplicar correcciones",
        "Volver a ejecutar tests",
        "Verificar",
    ]
    assert plan.goal == "Corrige los errores de mi proyecto"


def test_debug_plan_detection_is_case_insensitive_and_keyword_based():
    planner = Planner()

    plan = planner.create_plan("ARREGLA los BUGS del sistema")

    assert len(plan.steps) == 7


# --- plan de construir funcionalidad nueva (Fase Reliability / Fase 7) ------


def test_build_request_produces_the_implement_test_verify_plan():
    planner = Planner()

    plan = planner.create_plan("Créame una función que valide un correo.")

    titles = [s.title for s in plan.steps]
    assert titles == [
        "Inspeccionar repositorio",
        "Descubrir tests",
        "Implementar funcionalidad",
        "Ejecutar tests",
        "Analizar resultado",
        "Ajustar implementación",
        "Volver a ejecutar tests",
        "Verificar",
    ]
    assert plan.goal == "Créame una función que valide un correo."


def test_build_plan_reuses_the_retest_and_verify_titles_the_runtime_recognizes():
    """Estos dos títulos exactos son los que AgentRuntime/VerificationEngine
    reconocen de verdad (_RETEST_STEP_TITLE / "Verificar") — si cambian acá
    sin cambiar en runtime.py, el plan de build nunca dispararía
    recuperación real ni quedaría sujeto a verificación real."""
    planner = Planner()

    plan = planner.create_plan("Implementá una clase Usuario nueva.")

    titles = {s.title for s in plan.steps}
    assert "Volver a ejecutar tests" in titles
    assert "Verificar" in titles


def test_is_build_request_requires_both_a_build_verb_and_a_code_noun():
    assert is_build_request("Créame una función que valide un correo.") is True
    assert is_build_request("Creá una lista de compras para el súper") is False  # sin sustantivo de código
    assert is_build_request("Función matemática interesante") is False  # sin verbo de construcción


def test_is_build_request_is_case_insensitive():
    assert is_build_request("IMPLEMENTA UNA CLASE NUEVA") is True


def test_debug_request_takes_priority_over_build_request_when_both_match():
    planner = Planner()

    plan = planner.create_plan("Corrige la función que implementaste con errores")

    assert is_debug_request("Corrige la función que implementaste con errores") is True
    assert plan.steps[0].title == "Inspeccionar repositorio"
    assert [s.title for s in plan.steps] == [
        "Inspeccionar repositorio", "Descubrir tests", "Ejecutar tests",
        "Analizar fallas", "Aplicar correcciones", "Volver a ejecutar tests", "Verificar",
    ]


def test_generic_conversational_requests_never_trigger_a_build_plan():
    for frase in ("Hola JARVIS", "¿Estás ahí?", "¿Cómo estás?", "¿Qué puedes hacer?", "¿Quién eres?"):
        assert is_build_request(frase) is False
        assert is_debug_request(frase) is False


# --- dependencias / pasos bloqueados ----------------------------------------


def test_next_ready_step_returns_the_first_step_without_dependencies():
    planner = Planner()
    plan = planner.create_plan("Corrige los errores de mi proyecto")

    ready = plan.next_ready_step()

    assert ready is not None
    assert ready.title == "Inspeccionar repositorio"
    assert ready.status == PlanStepStatus.READY


def test_steps_with_unmet_dependencies_are_blocked():
    planner = Planner()
    plan = planner.create_plan("Corrige los errores de mi proyecto")

    plan.next_ready_step()  # marca READY el primero, BLOCKED al resto

    bloqueados = {s.title for s in plan.steps if s.status == PlanStepStatus.BLOCKED}
    assert "Descubrir tests" in bloqueados
    assert "Verificar" in bloqueados


def test_completing_a_step_unblocks_its_dependent():
    planner = Planner()
    plan = planner.create_plan("Corrige los errores de mi proyecto")

    primero = plan.next_ready_step()
    primero.status = PlanStepStatus.COMPLETED

    segundo = plan.next_ready_step()
    assert segundo.title == "Descubrir tests"
    assert segundo.status == PlanStepStatus.READY


def test_plan_is_not_complete_until_every_step_is_completed():
    plan = Plan(goal="x", steps=[PlanStep(title="a", description="a"), PlanStep(title="b", description="b")])

    assert plan.is_complete() is False

    plan.steps[0].status = PlanStepStatus.COMPLETED
    assert plan.is_complete() is False

    plan.steps[1].status = PlanStepStatus.COMPLETED
    assert plan.is_complete() is True


def test_skipped_steps_count_towards_completion():
    plan = Plan(goal="x", steps=[PlanStep(title="a", description="a", status=PlanStepStatus.SKIPPED)])

    assert plan.is_complete() is True


def test_has_unrecoverable_failure_finds_a_failed_step():
    plan = Plan(goal="x", steps=[PlanStep(title="a", description="a", status=PlanStepStatus.FAILED)])

    assert plan.has_unrecoverable_failure() is not None


def test_has_unrecoverable_failure_is_none_when_nothing_failed():
    plan = Plan(goal="x", steps=[PlanStep(title="a", description="a", status=PlanStepStatus.COMPLETED)])

    assert plan.has_unrecoverable_failure() is None


# --- actualización de plan (adaptativo) -------------------------------------


def test_insert_steps_before_adds_real_investigation_steps():
    planner = Planner()
    plan = planner.create_plan("Corrige los errores de mi proyecto")
    fix_step = next(s for s in plan.steps if s.title == "Aplicar correcciones")

    nuevo = PlanStep(title="Investigar dependencia faltante", description="pip install jwt")
    planner.insert_steps_before(plan, fix_step.id, [nuevo])

    titles = [s.title for s in plan.steps]
    assert titles.index("Investigar dependencia faltante") == titles.index("Aplicar correcciones") - 1


def test_insert_steps_before_makes_the_target_depend_on_the_new_steps():
    planner = Planner()
    plan = planner.create_plan("Corrige los errores de mi proyecto")
    fix_step = next(s for s in plan.steps if s.title == "Aplicar correcciones")
    fix_step.status = PlanStepStatus.FAILED
    fix_step.error = "ModuleNotFoundError: jwt"

    nuevo = PlanStep(title="Instalar dependencia", description="pip install pyjwt")
    planner.insert_steps_before(plan, fix_step.id, [nuevo])

    assert nuevo.id in fix_step.dependencies
    assert fix_step.status == PlanStepStatus.PENDING  # se resetea para reintentar
    assert fix_step.error is None


def test_insert_steps_before_unknown_target_appends_at_the_end():
    planner = Planner()
    plan = Plan(goal="x", steps=[PlanStep(title="a", description="a")])
    extra = PlanStep(title="b", description="b")

    planner.insert_steps_before(plan, "no-existe", [extra])

    assert plan.steps[-1] is extra


def test_insert_steps_before_with_empty_list_does_nothing():
    planner = Planner()
    plan = Plan(goal="x", steps=[PlanStep(title="a", description="a")])

    planner.insert_steps_before(plan, plan.steps[0].id, [])

    assert len(plan.steps) == 1


# --- serialización -----------------------------------------------------------


def test_plan_step_round_trips_through_dict():
    original = PlanStep(
        title="t", description="d", status=PlanStepStatus.RUNNING,
        dependencies=["a", "b"], attempts=2, result="ok", error=None,
    )

    restored = PlanStep.from_dict(original.to_dict())

    assert restored == original


def test_plan_round_trips_through_dict():
    planner = Planner()
    original = planner.create_plan("Corrige los errores de mi proyecto")
    original.steps[0].status = PlanStepStatus.COMPLETED
    original.status = "running"

    restored = Plan.from_dict(original.to_dict())

    assert restored.goal == original.goal
    assert restored.status == "running"
    assert [s.title for s in restored.steps] == [s.title for s in original.steps]
    assert restored.steps[0].status == PlanStepStatus.COMPLETED


def test_plan_to_dict_reflects_current_completed_and_failed_step_ids():
    plan = Plan(
        goal="x",
        steps=[
            PlanStep(title="a", description="a", status=PlanStepStatus.COMPLETED),
            PlanStep(title="b", description="b", status=PlanStepStatus.FAILED),
            PlanStep(title="c", description="c", status=PlanStepStatus.PENDING),
        ],
    )

    data = plan.to_dict()

    assert data["completed_step_ids"] == [plan.steps[0].id]
    assert data["failed_step_ids"] == [plan.steps[1].id]


def test_plan_from_dict_with_missing_optional_fields_does_not_raise():
    minimal = {"goal": "x", "steps": []}

    plan = Plan.from_dict(minimal)

    assert plan.goal == "x"
    assert plan.rationale == ""
    assert plan.steps == []
    assert plan.status == "pending"
