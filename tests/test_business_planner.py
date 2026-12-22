from __future__ import annotations

import pytest

from app.business.models import Evidence, Opportunity, OpportunityStatus
from app.business.planner import BusinessPlanStore, TaskStatus, build_business_plan


def _opportunity(*, status: OpportunityStatus = OpportunityStatus.VALIDATED) -> Opportunity:
    return Opportunity(
        title="Automatización de reservas", problem="Reservas manuales lentas", target_customer="Restaurantes pequeños",
        evidence=(Evidence(source="Estudio", summary="El problema aparece en entrevistas.", url="https://example.test/a"),),
        estimates={"technical_complexity": 40, "automation_potential": 70, "initial_budget_usd": 125},
        status=status, opportunity_id="opportunity-123",
    )


def test_solo_planifica_oportunidades_validadas():
    with pytest.raises(ValueError, match="validated"):
        build_business_plan(_opportunity(status=OpportunityStatus.RESEARCHING))


def test_el_plan_es_determinista_y_declara_dependencias_y_aprobaciones():
    first = build_business_plan(_opportunity())
    second = build_business_plan(_opportunity())

    assert first.plan_id == second.plan_id
    assert [task.task_id for task in first.tasks] == [task.task_id for task in second.tasks]
    assert first.estimated_cost_usd == 125
    assert {gate.kind.value for gate in first.approval_gates} == {"external_contact", "publication", "spend"}
    sensitive = [task for task in first.tasks if task.approval_gate_id]
    assert sensitive and all(task.status is TaskStatus.AWAITING_APPROVAL for task in sensitive)
    review = next(task for task in first.tasks if task.task_id == "review-results")
    assert set(review.depends_on) == {"approve-contact", "approve-publication", "approve-spend"}


def test_plan_store_persiste_y_recupera_el_plan(tmp_path):
    store = BusinessPlanStore(tmp_path / "jarvis.db")
    plan = build_business_plan(_opportunity())
    store.save(plan)

    loaded = store.get(plan.plan_id)
    assert loaded is not None
    assert loaded.to_dict() == plan.to_dict()
    assert [item.plan_id for item in store.list_for_opportunity(plan.opportunity_id)] == [plan.plan_id]
