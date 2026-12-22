from app.business.workflow_templates import INCOME_ENGINE_CYCLE_NAME, income_engine_cycle


def test_income_engine_cycle_is_manual_and_links_safe_business_phases():
    workflow = income_engine_cycle()

    assert workflow.name == INCOME_ENGINE_CYCLE_NAME
    assert workflow.trigger is None
    assert workflow.inputs == {"id_oportunidad": None, "moneda": "COP"}
    assert [step.tool for step in workflow.steps[:-1]] == [
        "validar_oportunidad", "planificar_oportunidad", "listar_leads", "resumen_financiero",
    ]
    assert workflow.steps[-1].kind == "prompt"
