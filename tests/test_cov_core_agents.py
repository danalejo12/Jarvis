"""Cobertura de ramas residuales de app/agents/*."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.agents import engine as engine_mod
from app.agents import manager as manager_mod
from app.agents.base import AgentStatus, result_timed
from app.agents.factory import build_runtime_factory
from app.agents.manager import AgentManager
from app.agents.registry import AgentRegistry
from app.agents.specs import AGENT_SPECS, AgentSpec, get_all_agent_specs, load_custom_agents
from app.ai.jarvis_core import JarvisCore
from app.interfaces.tool import RiskLevel, Tool, ToolResult
from tests.test_agent_registry import _CODING_SPEC, _StubAgent


class _Tool(Tool):
    def __init__(self, name: str) -> None:
        self.name = name
        self.description = name
        self.risk_level = RiskLevel.SAFE
        self.input_schema = {"type": "object", "properties": {}}

    async def execute(self, **kwargs: Any) -> ToolResult:
        return ToolResult(success=True, output="ok")


class _Provider:
    async def generate(self, *a: Any, **k: Any) -> Any:  # pragma: no cover - nunca se llama
        raise AssertionError("no debe llamarse")


# ---------------------------------------------------------------- base.py
def test_system_prompt_y_result_timed_sin_fechas() -> None:
    agent = _StubAgent(_CODING_SPEC)
    assert agent.system_prompt == "Eres un agente de programación."
    res = result_timed(
        agent, AgentStatus.COMPLETED, started_at=None, finished_at=None  # type: ignore[arg-type]
    )
    assert res.duration_seconds is None
    assert res.agent_id == "coding"


# ---------------------------------------------------------------- engine.py
def test_render_verification_no_dict_devuelve_generico() -> None:
    assert engine_mod._render_verification(["no", "dict"]) == "Verificado"  # type: ignore[arg-type]
    assert engine_mod._render_verification({"summary": "ok"}) == "Verificado: ok"


# ---------------------------------------------------------------- factory.py
def test_runtime_factory_core_factory_limita_tools(tmp_path: Path) -> None:
    tools = {"leer_archivo": _Tool("leer_archivo"), "otra": _Tool("otra")}
    factory = build_runtime_factory(_Provider(), tmp_path / "db.sqlite", tools)  # type: ignore[arg-type]
    agent = _StubAgent(_CODING_SPEC)
    runtime = factory(agent)
    core = runtime._core_factory()
    assert isinstance(core, JarvisCore)
    assert set(core.tools) == {"leer_archivo"}


# ---------------------------------------------------------------- manager.py
def test_score_suma_por_permiso_de_tool() -> None:
    agent = _StubAgent(_CODING_SPEC)
    # "leer_archivo" solo coincide como nombre de tool permitida.
    assert manager_mod._score(agent, ["leer_archivo"]) == 1


async def test_history_se_recorta_al_limite(monkeypatch: Any) -> None:
    monkeypatch.setattr(manager_mod, "_HISTORY_LIMIT", 3)
    reg = AgentRegistry()
    reg.register(_StubAgent(_CODING_SPEC))
    manager = AgentManager(reg, default_timeout_seconds=1)
    for i in range(5):
        await manager.execute("coding", f"t{i}")
    hist = manager.history(limit=50)
    assert len(hist) == 3


# ---------------------------------------------------------------- specs.py
def _nota(dir_: Path, nombre: str, texto: str) -> None:
    dir_.mkdir(parents=True, exist_ok=True)
    (dir_ / nombre).write_text(texto, encoding="utf-8")


def test_load_custom_agents_sin_directorio(tmp_path: Path) -> None:
    assert load_custom_agents(tmp_path) == {}
    assert get_all_agent_specs(None) == AGENT_SPECS


def test_load_custom_agents_variantes(tmp_path: Path) -> None:
    d = tmp_path / "Sistema" / "Agentes"
    _nota(
        d,
        "a_full.md",
        "---\nid: traductor\nname: Traductor\ndescription: traduce\n"
        "tool_names:\n  - leer_archivo\n---\nEres un traductor.\n",
    )
    _nota(d, "b_min.md", "---\nfoo: 1\n---\nPrompt mínimo\n")
    _nota(d, "c_toolsbad.md", "---\nid: raro\ntool_names: nope\n---\nX\n")
    _nota(d, "d_sin_frontmatter.md", "solo texto sin frontmatter")
    _nota(d, "e_yaml_roto.md", "---\nid: [sin cerrar\n---\nX\n")
    _nota(d, "f_vacio.md", "---\n\n---\nVacío\n")

    custom = load_custom_agents(tmp_path)
    t = custom["traductor"]
    assert isinstance(t, AgentSpec)
    assert t.name == "Traductor" and t.description == "traduce"
    assert t.system_prompt == "Eres un traductor."
    assert t.tool_names == frozenset({"leer_archivo"})
    assert custom["b_min"].name == "b_min" and custom["b_min"].tool_names == frozenset()
    assert custom["raro"].tool_names == frozenset()
    assert "d_sin_frontmatter" not in custom
    assert "e_yaml_roto" not in custom
    assert custom["f_vacio"].system_prompt == "Vacío"

    todos = get_all_agent_specs(tmp_path)
    assert "traductor" in todos and "coding" in todos
