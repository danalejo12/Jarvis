from __future__ import annotations

from typing import Any

import pytest

from app.ai.context import ConversationContext
from app.ai.jarvis_core import JarvisCore
from app.database.db import init_db
from app.interfaces.llm_provider import LLMProvider, LLMResponse, Message, ToolCall
from app.interfaces.tool import RiskLevel, Tool, ToolResult


class _StubProvider(LLMProvider):
    """LLMProvider de prueba que devuelve una secuencia fija de respuestas."""

    def __init__(self, responses: list[LLMResponse]) -> None:
        self._responses = list(responses)
        self.calls: list[list[Message]] = []

    async def generate(
        self, messages: list[Message], tools: list[dict[str, Any]] | None = None
    ) -> LLMResponse:
        self.calls.append(messages)
        return self._responses.pop(0)


class _EchoTool(Tool):
    name = "echo"
    description = "Devuelve el texto recibido"
    risk_level = RiskLevel.SAFE
    input_schema = {
        "type": "object",
        "properties": {"text": {"type": "string"}},
        "required": ["text"],
    }

    async def execute(self, **kwargs: Any) -> ToolResult:
        return ToolResult(success=True, output=kwargs["text"])


class _FailingTool(Tool):
    name = "boom"
    description = "Siempre falla"
    risk_level = RiskLevel.SAFE
    input_schema = {"type": "object", "properties": {}}

    async def execute(self, **kwargs: Any) -> ToolResult:
        raise RuntimeError("fallo simulado")


@pytest.fixture
def context(tmp_path) -> ConversationContext:
    db_path = tmp_path / "jarvis.db"
    init_db(db_path)
    return ConversationContext(db_path)


@pytest.mark.asyncio
async def test_think_returns_direct_response_without_tools(context):
    provider = _StubProvider([LLMResponse(content="Hola, soy JARVIS.")])
    core = JarvisCore(provider, context)

    result = await core.think("Hola")

    assert result == "Hola, soy JARVIS."
    assert context.messages[0].role == "user"
    assert context.messages[0].content == "Hola"


@pytest.mark.asyncio
async def test_think_executes_registered_tool_and_continues(context):
    tool_call = ToolCall(id="call_1", name="echo", input={"text": "ping"})
    provider = _StubProvider(
        [
            LLMResponse(content="", tool_calls=[tool_call]),
            LLMResponse(content="La herramienta respondió: ping"),
        ]
    )
    core = JarvisCore(provider, context, tools={"echo": _EchoTool()})

    result = await core.think("usa echo con ping")

    assert result == "La herramienta respondió: ping"
    # El segundo llamado al provider debe incluir el resultado de la tool.
    second_call_messages = provider.calls[1]
    tool_result_message = second_call_messages[-1]
    assert tool_result_message.tool_results[0].content == "ping"
    assert tool_result_message.tool_results[0].is_error is False


@pytest.mark.asyncio
async def test_think_reports_unknown_tool(context):
    tool_call = ToolCall(id="call_1", name="no_existe", input={})
    provider = _StubProvider(
        [
            LLMResponse(content="", tool_calls=[tool_call]),
            LLMResponse(content="No pude usar esa herramienta."),
        ]
    )
    core = JarvisCore(provider, context, tools={"echo": _EchoTool()})

    result = await core.think("usa una tool que no existe")

    assert result == "No pude usar esa herramienta."
    tool_result = provider.calls[1][-1].tool_results[0]
    assert tool_result.is_error is True


@pytest.mark.asyncio
async def test_think_reports_tool_execution_error(context):
    tool_call = ToolCall(id="call_1", name="boom", input={})
    provider = _StubProvider(
        [
            LLMResponse(content="", tool_calls=[tool_call]),
            LLMResponse(content="La herramienta falló."),
        ]
    )
    core = JarvisCore(provider, context, tools={"boom": _FailingTool()})

    result = await core.think("usa boom")

    assert result == "La herramienta falló."
    tool_result = provider.calls[1][-1].tool_results[0]
    assert tool_result.is_error is True
    assert "fallo simulado" in tool_result.content


class _FakePermissionManager:
    def __init__(self, authorized: bool) -> None:
        self.authorized = authorized
        self.authorize_calls: list[str] = []
        self.log_calls: list[dict] = []

    async def authorize(self, tool: Tool) -> bool:
        self.authorize_calls.append(tool.name)
        return self.authorized

    def log(self, **kwargs) -> None:
        self.log_calls.append(kwargs)


@pytest.mark.asyncio
async def test_think_executes_tool_when_permission_manager_authorizes(context):
    tool_call = ToolCall(id="call_1", name="echo", input={"text": "ping"})
    provider = _StubProvider(
        [
            LLMResponse(content="", tool_calls=[tool_call]),
            LLMResponse(content="listo"),
        ]
    )
    permissions = _FakePermissionManager(authorized=True)
    core = JarvisCore(provider, context, tools={"echo": _EchoTool()}, permission_manager=permissions)

    await core.think("usa echo con ping")

    assert permissions.authorize_calls == ["echo"]
    assert len(permissions.log_calls) == 1
    assert permissions.log_calls[0]["authorized"] is True
    assert permissions.log_calls[0]["result"] == "ping"


@pytest.mark.asyncio
async def test_think_blocks_tool_when_permission_manager_denies(context):
    tool_call = ToolCall(id="call_1", name="echo", input={"text": "ping"})
    provider = _StubProvider(
        [
            LLMResponse(content="", tool_calls=[tool_call]),
            LLMResponse(content="El usuario no lo autorizó."),
        ]
    )
    permissions = _FakePermissionManager(authorized=False)
    core = JarvisCore(provider, context, tools={"echo": _EchoTool()}, permission_manager=permissions)

    result = await core.think("usa echo con ping")

    assert result == "El usuario no lo autorizó."
    tool_result = provider.calls[1][-1].tool_results[0]
    assert tool_result.is_error is True
    assert "no autorizó" in tool_result.content
    assert permissions.log_calls[0]["authorized"] is False
