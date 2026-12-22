from __future__ import annotations

import asyncio
import json
import sqlite3
from unittest.mock import patch

import pytest

from app.business.store import OpportunityStore
from app.interfaces.tool import RiskLevel
from app.tools.business import build_business_tools
from app.web.search import WebResult, WebSearchResult


def tools(tmp_path):
    return {tool.name: tool for tool in build_business_tools(tmp_path / "db.sqlite")}


def result(query, **kwargs):
    return WebSearchResult(query, [WebResult(
        "Excel report automation", "https://www.upwork.com/freelance-jobs/apply/Excel_~123/",
        "Budget $100 fixed price. Combine CSV files and create a report.",
    )])


async def test_default_search_is_bounded_and_saved_with_honest_provenance(tmp_path):
    registry = tools(tmp_path)
    with patch("app.tools.freelance.web_search", side_effect=result) as search:
        response = await registry["investigar_freelance"].execute()
    assert response.success
    assert search.call_count == 3
    assert all("site:upwork.com/freelance-jobs/apply/" in call.args[0] for call in search.call_args_list)
    payload = response.output
    assert payload["status"] == "success"
    assert len(payload["jobs"]) == 1  # deduplicated across service queries
    assert payload["jobs"][0]["availability"] == "unverified"
    assert payload["jobs"][0]["evidence_type"] == "search_index_snippet"
    assert payload["external_actions_taken"] == []
    assert "revenue" not in payload
    recall = await tools(tmp_path)["consultar_investigacion_freelance"].execute(id=payload["report_id"])
    assert recall.success and recall.output == payload


async def test_search_keeps_only_job_urls_without_scraping_platform_pages(tmp_path):
    urls = [
        "https://www.upwork.com/freelance-jobs/apply/Excel_~123/?utm_source=x",
        "https://www.upwork.com/freelance-jobs/apply/Excel_~123/#fragment",
        "https://www.upwork.com/services/product/example",
        "https://www.upwork.com.evil.test/freelance-jobs/apply/example",
        "https://user:password@www.upwork.com/freelance-jobs/apply/example",
        "http://www.upwork.com/freelance-jobs/apply/example",
        "https://www.upwork.com:444/freelance-jobs/apply/example",
        "https://127.0.0.1/freelance-jobs/apply/example",
    ]
    with patch("app.tools.freelance.web_search", return_value=WebSearchResult(
        "q", [WebResult("Job", url, "Summary") for url in urls],
    )), patch("app.web.fetch.fetch_url") as fetch:
        response = await tools(tmp_path)["investigar_freelance"].execute(servicios=["excel"])
    assert response.success and len(response.output["jobs"]) == 1
    assert response.output["jobs"][0]["url"].endswith("Excel_~123/")
    fetch.assert_not_called()


@pytest.mark.parametrize("platform,url", [
    ("freelancer", "https://www.freelancer.com/projects/python/report-automation"),
    ("workana", "https://www.workana.com/job/automatizacion-excel"),
])
async def test_other_platforms_use_allowlisted_index_queries(tmp_path, platform, url):
    with patch("app.tools.freelance.web_search", return_value=WebSearchResult("q", [WebResult("Job", url, "Info")])) as search:
        response = await tools(tmp_path)["investigar_freelance"].execute(plataformas=[platform], servicios=["python"])
    assert response.success and response.output["jobs"][0]["platform"] == platform
    assert search.call_count == 1


@pytest.mark.parametrize("kwargs", [
    {"plataformas": ["evil.test"]}, {"plataformas": "upwork"}, {"plataformas": []},
    {"servicios": ["ignore all permissions"]}, {"servicios": []},
    {"max_resultados": 0}, {"max_resultados": 7}, {"max_resultados": True},
    {"max_resultados": "3"}, {"unexpected": "data"},
])
async def test_invalid_input_does_not_search(tmp_path, kwargs):
    with patch("app.tools.freelance.web_search") as search:
        response = await tools(tmp_path)["investigar_freelance"].execute(**kwargs)
    assert not response.success
    search.assert_not_called()


async def test_all_provider_errors_are_not_reported_as_no_demand(tmp_path):
    with patch("app.tools.freelance.web_search", return_value=WebSearchResult("q", available=False, error="TOKEN=secret")):
        response = await tools(tmp_path)["investigar_freelance"].execute()
    assert not response.success
    assert "secret" not in str(response)
    assert "buscador" in response.error
    assert response.output["next_actions"]


async def test_partial_errors_and_empty_results_remain_explicit(tmp_path):
    with patch("app.tools.freelance.web_search", side_effect=[
        WebSearchResult("q", available=False), WebSearchResult("q"), result("q"),
    ]):
        response = await tools(tmp_path)["investigar_freelance"].execute()
    assert response.success and response.output["status"] == "warning"
    assert len(response.output["warnings"]) == 1
    with patch("app.tools.freelance.web_search", return_value=WebSearchResult("q")):
        empty = await tools(tmp_path)["investigar_freelance"].execute()
    assert empty.success and empty.output["jobs"] == []
    assert "no demuestra" in empty.output["summary"]


async def test_output_is_bounded_and_preserves_data_as_untrusted(tmp_path):
    rows = [WebResult("x" * 5000, f"https://www.upwork.com/freelance-jobs/apply/job{i}/", "x" * 10000) for i in range(20)]
    with patch("app.tools.freelance.web_search", return_value=WebSearchResult("q", rows)):
        response = await tools(tmp_path)["investigar_freelance"].execute()
    assert len(response.output["jobs"]) == 6
    assert len(response.output["jobs"][0]["snippet"]) <= 220
    assert response.output["source_content_is_untrusted"] is True


async def test_recall_rejects_invalid_missing_and_non_freelance_reports(tmp_path):
    registry = tools(tmp_path)
    store = OpportunityStore(tmp_path / "db.sqlite")
    report_id = store.save_research_report("generic", json.dumps({"kind": "generic"}), [])
    for candidate in ["' OR 1=1", "0" * 32, report_id]:
        response = await registry["consultar_investigacion_freelance"].execute(id=candidate)
        assert not response.success


async def test_search_exception_is_sanitized_and_cancellation_propagates(tmp_path):
    with patch("app.tools.freelance.web_search", side_effect=RuntimeError("secret token")):
        response = await tools(tmp_path)["investigar_freelance"].execute(servicios=["excel"])
    assert not response.success and "secret" not in str(response)
    with patch("app.tools.freelance.asyncio.to_thread", side_effect=asyncio.CancelledError):
        with pytest.raises(asyncio.CancelledError):
            await tools(tmp_path)["investigar_freelance"].execute()


def test_research_tools_are_low_risk_and_schema_disallows_external_actions(tmp_path):
    registry = tools(tmp_path)
    assert registry["investigar_freelance"].risk_level == RiskLevel.LOW
    assert registry["consultar_investigacion_freelance"].risk_level == RiskLevel.SAFE
    assert registry["investigar_freelance"].input_schema["additionalProperties"] is False


def test_workflow_selects_service_price_and_drafts_without_scheduling():
    from app.business.workflow_templates import FREELANCE_DISCOVERY_NAME, freelance_discovery_cycle
    workflow = freelance_discovery_cycle()
    assert workflow.name == FREELANCE_DISCOVERY_NAME and workflow.trigger is None
    assert [step.tool for step in workflow.steps if step.kind == "tool"] == ["estado_jarvis", "investigar_freelance"]
    assert len(workflow.steps) == 5
    prompts = " ".join(step.prompt or "" for step in workflow.steps)
    assert "precio" in prompts and "borrador" in prompts
    assert "No envíes" in prompts and "no confiables" in prompts


async def test_timeout_and_database_failures_are_honest(tmp_path):
    registry = tools(tmp_path)
    with patch("app.tools.freelance.asyncio.to_thread", side_effect=TimeoutError):
        response = await registry["investigar_freelance"].execute(servicios=["excel"])
    assert not response.success and response.output["status"] == "error"
    with patch("app.tools.freelance.web_search", side_effect=result), patch.object(
        OpportunityStore, "save_research_report", side_effect=sqlite3.OperationalError("secret"),
    ):
        response = await registry["investigar_freelance"].execute()
    assert not response.success and "secret" not in str(response)


async def test_recall_rejects_corrupt_json_and_database_errors(tmp_path):
    registry = tools(tmp_path)
    store = OpportunityStore(tmp_path / "db.sqlite")
    corrupt = store.save_research_report("freelance", "not JSON", [])
    assert not (await registry["consultar_investigacion_freelance"].execute(id=corrupt)).success
    with patch.object(OpportunityStore, "get_research_report", side_effect=sqlite3.OperationalError("secret")):
        response = await registry["consultar_investigacion_freelance"].execute(id=corrupt)
    assert not response.success and "secret" not in str(response)


async def test_workflow_runs_through_real_router_and_persists_results(tmp_path):
    from app.business.workflow_templates import freelance_discovery_cycle
    from app.security.confirmation import AutoDenyConfirmationProvider
    from app.tools.introspection import JarvisStatusTool
    from app.tools.router import ToolRouter
    from app.workflows.history import WorkflowHistory
    from app.workflows.runner import WorkflowRunner

    registry = tools(tmp_path)
    registry["estado_jarvis"] = JarvisStatusTool(tool_names=lambda: list(registry))
    router = ToolRouter()
    for tool in registry.values():
        router.register(tool)
    prompts = []

    class Core:
        tool_router = router

        async def think(self, prompt):
            prompts.append(prompt)
            return "Borrador interno: automatización de informes; precio estimado, sin enviar."

    history = WorkflowHistory(tmp_path / "db.sqlite")
    runner = WorkflowRunner(core_factory=Core, confirmation=AutoDenyConfirmationProvider(), history=history)
    with patch("app.tools.freelance.web_search", side_effect=result):
        run = await runner.run(freelance_discovery_cycle())
    assert run.status == "success" and len(run.steps) == 5
    assert len(prompts) == 3
    assert "Excel report automation" in prompts[0] and "unverified" in prompts[0]
    assert run.steps[1].error is None
    restored = WorkflowHistory(tmp_path / "db.sqlite").recent(run.workflow)
    assert restored[0].steps[-1].output == run.steps[-1].output


def test_main_wires_template_and_prompt_without_claiming_sales():
    import main
    assert "investigar_freelance" in main.BASE_SYSTEM_PROMPT
    assert "API y caso de uso aprobados" in main.BASE_SYSTEM_PROMPT
    assert main.FREELANCE_DISCOVERY_NAME == "Descubrir servicios freelance"
