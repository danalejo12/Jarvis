from __future__ import annotations

from typing import Any

import pytest

from app.agents.base import AgentResult, AgentStatus, BaseAgent
from app.agents.registry import AgentRegistry
from app.agents.specs import AgentSpec
from app.interfaces.tool import RiskLevel, Tool, ToolResult

_CODING_SPEC = AgentSpec(
    id="coding",
    name="CodingAgent",
    description=(
        "Escribe y ejecuta código, scripts o comandos — programación, "
        "automatización y diagnósticos técnicos."
    ),
    system_prompt="Eres un agente de programación.",
    tool_names=frozenset({"leer_archivo", "escribir_archivo", "ejecutar_comando"}),
)

_RESEARCH_SPEC = AgentSpec(
    id="research",
    name="ResearchAgent",
    description="Investiga información en memoria y archivos locales, y resume lo que encuentra.",
    system_prompt="Eres un agente de investigación.",
    tool_names=frozenset({"buscar_notas", "leer_nota", "listar_notas"}),
)


class _StubAgent(BaseAgent):
    def __init__(
        self,
        spec: AgentSpec,
        *,
        result: AgentStatus = AgentStatus.COMPLETED,
        delay: float = 0.0,
        capabilities: frozenset[str] = frozenset(),
    ) -> None:
        super().__init__(spec, capabilities=capabilities)
        self.called_with: list[str] = []
        self._result = result
        self._delay = delay

    async def execute(self, task: str, **kwargs: Any) -> AgentResult:
        self.called_with.append(task)
        if self._delay:
            import asyncio

            await asyncio.sleep(self._delay)
        return AgentResult(
            agent_id=self.agent_id,
            status=self._result,
            output=f"ok {task}" if self._result is AgentStatus.COMPLETED else "",
            error=None if self._result is AgentStatus.COMPLETED else "falló",
            evidence=("tests/test_x.py",) if self._result is AgentStatus.COMPLETED else (),
        )


class _FakeTool(Tool):
    def __init__(self, name: str) -> None:
        self.name = name
        self.description = f"tool falsa {name}"
        self.risk_level = RiskLevel.SAFE
        self.input_schema = {"type": "object", "properties": {}}

    async def execute(self, **kwargs: Any) -> ToolResult:
        return ToolResult(success=True, output="ok")


@pytest.fixture
def coding_agent() -> _StubAgent:
    return _StubAgent(_CODING_SPEC, capabilities=frozenset({"coding", "python"}))


@pytest.fixture
def registry(coding_agent: _StubAgent) -> AgentRegistry:
    reg = AgentRegistry()
    reg.register_many(
        [
            coding_agent,
            _StubAgent(_RESEARCH_SPEC, capabilities=frozenset({"research", "memory"})),
        ]
    )
    return reg


def test_registry_registers_and_lists(registry: AgentRegistry) -> None:
    assert len(registry) == 2
    assert registry.names() == ["coding", "research"]
    assert registry.get("coding") is not None
    assert registry.get("no-existe") is None


def test_registry_rejects_duplicate_id(coding_agent: _StubAgent) -> None:
    reg = AgentRegistry()
    reg.register(coding_agent)
    with pytest.raises(ValueError):
        reg.register(coding_agent)


def test_registry_by_capability(registry: AgentRegistry) -> None:
    coders = registry.by_capability("coding")
    assert [a.agent_id for a in coders] == ["coding"]
    # capabilities son exactas: "research" y "memory" son dos capabilities
    # distintas, por eso solo devuelve "research" con la exacta.
    assert [a.agent_id for a in registry.by_capability("research")] == ["research"]


def test_base_agent_exposes_spec_and_permissions(coding_agent: _StubAgent) -> None:
    assert coding_agent.agent_id == "coding"
    assert coding_agent.name == "CodingAgent"
    assert coding_agent.model_requirements == "default"
    assert coding_agent.permissions == _CODING_SPEC.tool_names


def test_permitted_tools_caps_at_spec(coding_agent: _StubAgent) -> None:
    tools = {
        "leer_archivo": _FakeTool("leer_archivo"),
        "ejecutar_comando": _FakeTool("ejecutar_comando"),
        "gmail_enviar": _FakeTool("gmail_enviar"),
    }
    vista = coding_agent.permitted_tools(tools)
    assert set(vista) == {"leer_archivo", "ejecutar_comando"}
    # la tool fuera de su especialidad nunca llega, aunque exista
    assert "gmail_enviar" not in vista