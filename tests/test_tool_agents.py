from __future__ import annotations

from typing import Any

import pytest

from app.agents.specs import AGENT_SPECS
from app.database.db import init_db
from app.interfaces.llm_provider import LLMProvider, LLMResponse, Message, ToolCall
from app.interfaces.tool import RiskLevel, Tool, ToolResult
from app.tools.agents import DelegateToAgentTool


class _RecordingProvider(LLMProvider):
    def __init__(self, responses: list[LLMResponse]) -> None:
        self._responses = list(responses)
        self.calls: list[list[Message]] = []
        self.last_tools: list[str] = []

    async def generate(
        self, messages: list[Message], tools: list[dict[str, Any]] | None = None
    ) -> LLMResponse:
        self.calls.append(messages)
        self.last_tools = [t["name"] for t in (tools or [])]
        return self._responses.pop(0)


class _FakeTool(Tool):
    def __init__(self, name: str) -> None:
        self.name = name
        self.description = f"tool falsa {name}"
        self.risk_level = RiskLevel.SAFE
        self.input_schema = {"type": "object", "properties": {}}

    async def execute(self, **kwargs: Any) -> ToolResult:
        return ToolResult(success=True, output="ok")


@pytest.fixture
def db_path(tmp_path):
    path = tmp_path / "jarvis.db"
    init_db(path)
    return path


async def test_delegate_scopes_tools_to_the_chosen_agent(db_path):
    provider = _RecordingProvider([LLMResponse(content="listo")])
    tools = {
        "leer_archivo": _FakeTool("leer_archivo"),
        "escribir_archivo": _FakeTool("escribir_archivo"),
        "listar_carpeta": _FakeTool("listar_carpeta"),
        "ejecutar_comando": _FakeTool("ejecutar_comando"),
        "info_sistema": _FakeTool("info_sistema"),  # no pertenece a "files"
    }
    delegate = DelegateToAgentTool(provider=provider, database_path=db_path, tools=tools)

    result = await delegate.execute(agente="files", tarea="Lee el archivo x.txt")

    assert result.success is True
    assert result.output == "listo"
    assert set(provider.last_tools) == {"leer_archivo", "escribir_archivo", "listar_carpeta"}


async def test_delegate_includes_agent_persona_and_task_in_the_prompt(db_path):
    provider = _RecordingProvider([LLMResponse(content="listo")])
    tools = {"info_sistema": _FakeTool("info_sistema")}
    delegate = DelegateToAgentTool(provider=provider, database_path=db_path, tools=tools)

    await delegate.execute(agente="system", tarea="Dime cuánta RAM hay libre")

    primer_mensaje = provider.calls[0][0]
    assert primer_mensaje.role == "user"
    assert AGENT_SPECS["system"].system_prompt in primer_mensaje.content
    assert "Dime cuánta RAM hay libre" in primer_mensaje.content


async def test_delegate_rejects_unknown_agent(db_path):
    provider = _RecordingProvider([])
    delegate = DelegateToAgentTool(provider=provider, database_path=db_path, tools={})

    result = await delegate.execute(agente="no-existe", tarea="algo")

    assert result.success is False
    assert "no-existe" in result.error
    assert provider.calls == []


async def test_delegate_reuses_the_same_permission_manager(db_path):
    class _FakePermissionManager:
        def __init__(self) -> None:
            self.authorize_calls: list[str] = []

        async def authorize(self, tool: Tool, parameters: dict | None = None) -> bool:
            self.authorize_calls.append(tool.name)
            return False

        def log(self, **kwargs: Any) -> None:
            pass

    tool_call = ToolCall(id="call_1", name="escribir_archivo", input={})
    provider = _RecordingProvider(
        [
            LLMResponse(content="", tool_calls=[tool_call]),
            LLMResponse(content="no autorizado"),
        ]
    )
    tools = {"escribir_archivo": _FakeTool("escribir_archivo")}
    permissions = _FakePermissionManager()
    delegate = DelegateToAgentTool(
        provider=provider, database_path=db_path, tools=tools, permission_manager=permissions
    )

    result = await delegate.execute(agente="files", tarea="Escribe algo")

    assert result.success is True
    assert result.output == "no autorizado"
    assert permissions.authorize_calls == ["escribir_archivo"]
