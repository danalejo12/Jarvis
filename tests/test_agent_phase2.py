from __future__ import annotations

from typing import Any

import pytest

from app.agents.base import AgentResult, AgentStatus
from app.agents.coding import CODING_PERMISOS_EXTRA, CodingAgent, coding_spec
from app.agents.factory import build_agent_manager, build_runtime_factory
from app.agents.research import RESEARCH_PERMISOS_EXTRA, ResearchAgent, research_spec
from app.agents.specs import AGENT_SPECS
from app.tools.agents import _resultado_a_toolresult
from app.interfaces.tool import RiskLevel, Tool, ToolResult


class _FakeTool(Tool):
    def __init__(self, name: str) -> None:
        self.name = name
        self.description = f"tool falsa {name}"
        self.risk_level = RiskLevel.SAFE
        self.input_schema = {"type": "object", "properties": {}}

    async def execute(self, **kwargs: Any) -> ToolResult:
        return ToolResult(success=True, output="ok")


class _FakeProvider:
    async def generate(self, messages, tools=None):
        raise AssertionError("el provider fake no debe llegar a generar")


def test_coding_spec_mantiene_base_y_extiende_tools() -> None:
    spec = coding_spec()
    base = AGENT_SPECS["coding"]
    assert spec.id == "coding"
    assert spec.name == "CodingAgent"
    assert spec.system_prompt.startswith(base.system_prompt)
    assert base.tool_names <= spec.tool_names
    assert CODING_PERMISOS_EXTRA <= spec.tool_names
    # las tools de ejecución nuevas están pero no se cuelan ajenas
    assert "gmail_enviar" not in spec.tool_names


def test_research_spec_mantiene_base_y_extiende_tools() -> None:
    spec = research_spec()
    base = AGENT_SPECS["research"]
    assert spec.id == "research"
    assert spec.name == "ResearchAgent"
    assert base.tool_names <= spec.tool_names
    assert RESEARCH_PERMISOS_EXTRA <= spec.tool_names
    assert "ejecutar_comando" not in spec.tool_names


def _tools_registro() -> dict[str, Tool]:
    nombres = {
        "leer_archivo",
        "escribir_archivo",
        "listar_carpeta",
        "ejecutar_comando",
        "opencode_iniciar",
        "opencode_estado",
        "opencode_cancelar",
        "git",
        "ejecutar_tests",
        "buscar_notas",
        "leer_nota",
        "listar_notas",
        "buscar_web",
        "fetch_url",
        "investigar",
        "consultar_memoria",
        "explorar_grafo",
        "ver_fuentes",
        "gmail_enviar",
    }
    return {n: _FakeTool(n) for n in nombres}


def test_build_agent_manager_registra_cuatro_agentes(tmp_path) -> None:
    manager = build_agent_manager(
        _FakeProvider(), tmp_path / "test.db", _tools_registro()
    )
    reg = manager._registry  # noqa: SLF001  (acceso de test)
    ids = set(reg.names())
    assert ids == {"coding", "research", "files", "system"}
    assert len(manager.history()) == 0


def test_build_agent_manager_permisos_recortan_el_core(tmp_path) -> None:
    """El `runtime_factory` de un agente aísla las tools: el core del
    CodingAgent no recibe gmail ni notas."""
    manager = build_agent_manager(_FakeProvider(), tmp_path / "test.db", _tools_registro())
    agent = manager._registry.get("coding")  # noqa: SLF001
    assert agent is not None
    assert "ejecutar_tests" in agent.permissions
    assert "buscar_notas" not in agent.permissions
    assert "gmail_enviar" not in agent.permissions

    vista = agent.permitted_tools(_tools_registro())
    assert "ejecutar_tests" in vista
    assert "opencode_iniciar" in vista
    assert "gmail_enviar" not in vista


def test_manager_selector_con_las_especs_reales(tmp_path) -> None:
    manager = build_agent_manager(_FakeProvider(), tmp_path / "test.db", _tools_registro())
    assert manager.select("escribe un script y corre sus tests").agent_id == "coding"
    assert manager.select("investiga en la web y resuelve").agent_id == "research"


def test_runtime_factory_construye_runtime_a_la_llamada(tmp_path) -> None:
    factory = build_runtime_factory(_FakeProvider(), tmp_path / "test.db", _tools_registro())
    agente = CodingAgent(factory)
    # construir la fábrica no construye el runtime todavía
    runtime = factory(agente)
    assert runtime is not None


async def test_resultado_completado_a_toolresult() -> None:
    r = AgentResult(
        agent_id="coding",
        status=AgentStatus.COMPLETED,
        output="Listo",
        evidence=("tests/test_x.py", "tests_ok=1"),
    )
    tr = _resultado_a_toolresult(r)
    assert tr.success is True
    assert "Listo" in tr.output
    assert "tests/test_x.py" in tr.output


async def test_resultado_fallido_a_toolresult() -> None:
    r = AgentResult(agent_id="coding", status=AgentStatus.FAILED, error="boom")
    tr = _resultado_a_toolresult(r)
    assert tr.success is False
    assert "boom" in (tr.error or "")


async def test_resultado_timeout_a_toolresult() -> None:
    r = AgentResult(agent_id="coding", status=AgentStatus.TIMEOUT)
    tr = _resultado_a_toolresult(r)
    assert tr.success is False
    assert "timeout" in (tr.error or "")