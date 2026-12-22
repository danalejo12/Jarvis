from __future__ import annotations

from unittest.mock import patch

from app.tools.business import _institutional_fallback, _research_query, build_business_tools
from app.web.fetch import FetchResult


def _tools(tmp_path):
    return {tool.name: tool for tool in build_business_tools(tmp_path / "jarvis.db")}


def test_colombian_small_business_research_prioritizes_institutional_sources():
    query = _research_query("automatización con IA para pymes en Colombia")

    assert "site:gov.co" in query
    assert "site:confecamaras.org.co" in query


def test_colombian_small_business_fallback_returns_institutional_urls():
    with patch("app.tools.business.fetch_url", return_value=FetchResult(
        url="https://example.test", title="", text="", status_code=200,
    )):
        sources = _institutional_fallback("automatización para pymes en Colombia", limit=3)

    assert len(sources) == 3
    assert all(source["url"].startswith("https://") for source in sources)
    assert all(source["trust_score"] >= 0.9 for source in sources)
    assert "uso de TIC" in sources[0]["snippet"]


async def test_crm_tools_keep_leads_local_and_do_not_contact_anyone(tmp_path):
    tools = _tools(tmp_path)

    created = await tools["registrar_lead"].execute(
        organizacion="Empresa ejemplo", nombre_contacto="Ana", proxima_accion="Preparar borrador",
    )
    listed = await tools["listar_leads"].execute()
    lead_id = created.output.split("[")[1].split("]")[0]
    updated = await tools["actualizar_lead"].execute(id=lead_id, etapa="qualified", nota="Interés declarado")

    assert created.success and "No se envió" in created.output
    assert listed.success and "Empresa ejemplo" in listed.output
    assert updated.success and "qualified" in updated.output and "No se envió" in updated.output


async def test_register_opportunity_accepts_spanish_evidence_fields(tmp_path):
    tools = _tools(tmp_path)

    result = await tools["registrar_oportunidad"].execute(
        titulo="Automatizaciones", problema="Procesos manuales", cliente_objetivo="Pymes",
        evidencia=[{"fuente": "Informe público", "resumen": "Describe tareas repetitivas.", "enlace": "https://example.com"}],
    )

    assert result.success
    assert "Oportunidad registrada" in result.output


async def test_register_opportunity_requires_a_public_verifiable_url(tmp_path):
    tools = _tools(tmp_path)

    result = await tools["registrar_oportunidad"].execute(
        titulo="Automatizaciones", problema="Procesos manuales", cliente_objetivo="Pymes",
        evidencia=[{"fuente": "Informe", "resumen": "Describe tareas repetitivas."}],
    )

    assert not result.success
    assert "URL pública verificable" in result.error


async def test_business_status_reads_persisted_opportunity_instead_of_vault(tmp_path):
    tools = _tools(tmp_path)
    created = await tools["registrar_oportunidad"].execute(
        titulo="Automatizaciones Colombia", problema="Procesos manuales", cliente_objetivo="MiPymes",
        evidencia=[{"fuente": "DANE", "resumen": "Fuente institucional", "enlace": "https://www.dane.gov.co"}],
    )
    status = await tools["consultar_oportunidad_negocio"].execute(titulo="Automatizaciones Colombia")

    assert created.success
    assert status.success
    assert "Estado=candidate" in status.output
    assert "No hay planes guardados" in status.output


async def test_finance_tools_only_summarize_manual_entries(tmp_path):
    tools = _tools(tmp_path)

    income = await tools["registrar_movimiento_financiero"].execute(
        tipo="income", monto=1000, descripcion="Venta declarada", moneda="COP",
    )
    expense = await tools["registrar_movimiento_financiero"].execute(
        tipo="expense", monto=250, descripcion="Insumos", categoria="direct_cost", moneda="COP",
    )
    summary = await tools["resumen_financiero"].execute(moneda="COP")

    assert income.success and expense.success
    assert "ingresos=1000.00" in summary.output
    assert "utilidad neta=750.00" in summary.output
    assert "no confirma pagos" in summary.output


async def test_experiment_tools_store_hypotheses_and_declared_results(tmp_path):
    tools = _tools(tmp_path)
    created = await tools["registrar_experimento"].execute(
        hipotesis="La propuesta clara recibe respuestas", resultado_esperado="Una respuesta", acciones=["Redactar borrador"],
    )
    experiment_id = created.output.split("[")[1].split("]")[0]
    evaluated = await tools["evaluar_experimento"].execute(
        id=experiment_id, resultado_observado="Sin respuesta", ingreso_declarado=0, costo_declarado=0, lecciones="Revisar propuesta",
    )

    assert created.success and "No se ejecutó" in created.output
    assert evaluated.success and "declarados" in evaluated.output


async def test_experiment_tool_rejects_external_pilots_but_normalizes_internal_action_objects(tmp_path):
    tools = _tools(tmp_path)
    blocked = await tools["registrar_experimento"].execute(
        hipotesis="x", resultado_esperado="y", acciones=[{"accion": "Implementar un piloto con clientes"}],
    )
    allowed = await tools["registrar_experimento"].execute(
        hipotesis="x", resultado_esperado="y", acciones=[{"accion": "Preparar un borrador interno"}],
    )

    assert not blocked.success and "aprobación humana" in blocked.error
    assert allowed.success
