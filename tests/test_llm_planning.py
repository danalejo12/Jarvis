"""Plan generado por el LLM, contexto entre pasos y verificación por paso."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any

from app.agent.llm_planning import _extract_json, check_step, draft_plan, step_prompt
from app.agent.planner import Plan, PlanStep
from app.agent.runtime import AgentRuntime
from app.agent.task import TaskStatus
from app.ai.context import ConversationContext
from app.ai.jarvis_core import JarvisCore
from app.application.events import EventBus
from app.database.db import init_db
from app.interfaces.llm_provider import LLMProvider, LLMResponse, Message


class _JsonProvider(LLMProvider):
    """Responde según el prompt: plan, veredicto o turno del agente."""

    def __init__(self, plan: Any, verdicts: list[dict[str, Any]], agent_reply: str = "Hecho: C:/x/informe.md") -> None:
        self._plan = plan
        self._verdicts = list(verdicts)
        self._agent_reply = agent_reply
        self.agent_prompts: list[str] = []

    async def generate(self, messages: list[Message], tools: list[dict[str, Any]] | None = None) -> LLMResponse:
        prompt = messages[-1].content or ""
        if "Eres el planificador" in prompt:
            return LLMResponse(content=f"```json\n{json.dumps(self._plan)}\n```")
        if "Eres el verificador" in prompt:
            veredicto = self._verdicts.pop(0) if len(self._verdicts) > 1 else self._verdicts[0]
            return LLMResponse(content=json.dumps(veredicto))
        self.agent_prompts.append(prompt)
        return LLMResponse(content=self._agent_reply)


def _factory(provider: LLMProvider):
    def _make() -> JarvisCore:
        db = Path(tempfile.mkdtemp()) / "j.db"
        init_db(db)
        return JarvisCore(provider, ConversationContext(db))

    return _make


_PLAN = {"steps": [
    {"title": "Investigar", "instruction": "Busca 3 fuentes", "done_when": "hay 3 URLs"},
    {"title": "Redactar", "instruction": "Escribe informe.md", "done_when": "existe informe.md"},
]}


def test_extract_json_tolerates_fences_and_noise() -> None:
    assert _extract_json('bla ```json\n{"a": {"b": 1}}\n``` fin') == {"a": {"b": 1}}
    assert _extract_json("sin json") is None
    assert _extract_json('{roto} {"ok": true}') == {"ok": True}


async def test_draft_plan_builds_linear_steps_with_criteria() -> None:
    plan = await draft_plan(_JsonProvider(_PLAN, [{"ok": True}]), "haz un informe")
    assert [s.title for s in plan.steps] == ["Investigar", "Redactar"]
    assert plan.steps[1].dependencies == [plan.steps[0].id]
    assert plan.steps[0].done_when == "hay 3 URLs"


async def test_draft_plan_returns_none_on_garbage() -> None:
    assert await draft_plan(_JsonProvider({"nope": 1}, [{"ok": True}]), "x") is None


def test_step_prompt_includes_previous_results_and_feedback() -> None:
    a = PlanStep(title="Investigar", description="busca", result="encontré 3 fuentes")
    b = PlanStep(title="Redactar", description="escribe", done_when="existe informe.md", attempts=2, error="falta el archivo")
    texto = step_prompt(Plan(goal="informe", steps=[a, b]), b)
    assert "encontré 3 fuentes" in texto and "existe informe.md" in texto and "falta el archivo" in texto


async def test_check_step_without_criteria_or_bad_verdict_accepts() -> None:
    step = PlanStep(title="t", description="d")
    assert (await check_step(_JsonProvider(_PLAN, [{"ok": True}]), Plan(goal="g"), step, "r", [])).ok
    step.done_when = "algo"
    raro = _JsonProvider(_PLAN, [{"veredicto": "si"}])
    assert (await check_step(raro, Plan(goal="g"), step, "r", [])).ok


async def test_runtime_uses_llm_plan_and_verifies_each_step() -> None:
    provider = _JsonProvider(_PLAN, [{"ok": True, "reason": "bien"}])
    runtime = AgentRuntime(_factory(provider), EventBus(), llm=provider)
    task = runtime.create_task("investiga y haz un informe sobre X")
    result = await runtime.run_task(task)

    assert result.status == TaskStatus.COMPLETED
    assert result.completed_steps == ["Investigar", "Redactar"]
    # El segundo paso recibe el resultado del primero como contexto.
    assert "Investigar: Hecho" in provider.agent_prompts[1]


async def test_failed_check_retries_step_with_feedback_then_passes() -> None:
    veredictos = [{"ok": False, "reason": "solo 1 URL"}, {"ok": True}, {"ok": True}]
    provider = _JsonProvider(_PLAN, veredictos)
    runtime = AgentRuntime(_factory(provider), EventBus(), llm=provider, max_retries=3)
    result = await runtime.run_task(runtime.create_task("investiga y haz un informe"))

    assert result.status == TaskStatus.COMPLETED
    assert len(provider.agent_prompts) == 3
    assert "solo 1 URL" in provider.agent_prompts[1]


async def test_step_never_passing_fails_task_after_retries() -> None:
    provider = _JsonProvider(_PLAN, [{"ok": False, "reason": "no cumple"}])
    runtime = AgentRuntime(_factory(provider), EventBus(), llm=provider, max_retries=2)
    result = await runtime.run_task(runtime.create_task("investiga y haz un informe"))

    assert result.status == TaskStatus.FAILED
    assert any("no cumple" in e for e in result.errors)


async def test_without_llm_generic_task_keeps_single_step() -> None:
    provider = _JsonProvider(_PLAN, [{"ok": True}])
    runtime = AgentRuntime(_factory(provider), EventBus())
    result = await runtime.run_task(runtime.create_task("hola"))
    assert result.status == TaskStatus.COMPLETED
    assert len(result.plan.steps) == 1


async def test_deterministic_engineering_plan_is_not_replaced() -> None:
    provider = _JsonProvider(_PLAN, [{"ok": True}])
    runtime = AgentRuntime(_factory(provider), EventBus(), llm=provider)
    task = runtime.create_task("corregí los errores de mi proyecto")
    pasos_antes = [s.title for s in task.plan.steps]
    await runtime._maybe_llm_plan(task)
    assert [s.title for s in task.plan.steps] == pasos_antes


def test_multistep_detector_separates_tasks_from_chat() -> None:
    from app.agent.llm_planning import is_multistep_request

    assert not is_multistep_request("hola")
    assert not is_multistep_request("¿qué hora es en Madrid ahora mismo?")
    assert not is_multistep_request("abre spotify")
    assert is_multistep_request("investiga el precio del dólar y hazme un informe en pdf")
    assert is_multistep_request("busca vuelos a Madrid y luego compara precios")


async def test_llm_can_be_a_lazy_factory_built_once() -> None:
    provider = _JsonProvider(_PLAN, [{"ok": True}])
    construidos = []

    def fabrica() -> LLMProvider:
        construidos.append(1)
        return provider

    runtime = AgentRuntime(_factory(provider), EventBus(), llm=fabrica)
    assert construidos == []  # nada se arma hasta que corre una tarea
    result = await runtime.run_task(runtime.create_task("investiga y haz un informe"))
    assert result.status == TaskStatus.COMPLETED
    assert construidos == [1]


def test_agent_settings_switch_primary_model() -> None:
    import dataclasses

    import main
    import dataclasses
    from app.core.config import load_settings

    base = dataclasses.replace(load_settings(), llm_provider="openai", openai_model="gpt-4o-mini", agent_model="gpt-5.4-mini")
    assert main._agent_settings(base).openai_model == "gpt-5.4-mini"
    assert main._agent_settings(dataclasses.replace(base, agent_model="")).openai_model == "gpt-4o-mini"
    google = dataclasses.replace(base, llm_provider="google", model="gemini-flash-lite-latest")
    assert main._agent_settings(google).model == "gpt-5.4-mini"


def test_multistep_detector_catches_web_projects() -> None:
    from app.agent.llm_planning import is_multistep_request

    assert is_multistep_request("Crea un sitio web estático con dos páginas y muéstrame el preview")
    assert not is_multistep_request("muéstrame la hora")


def test_agents_do_not_swap_the_local_model(tmp_path, monkeypatch):
    import main
    import dataclasses
    from app.core.config import load_settings

    monkeypatch.setenv("OLLAMA_MODEL", "qwen3:4b")
    settings = dataclasses.replace(load_settings(env_file=tmp_path / "no.env"),
                                   llm_provider="ollama", agent_model="mistral:latest")
    assert main._agent_settings(settings).ollama_model == "qwen3:4b"
