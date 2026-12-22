from __future__ import annotations

import pytest

from app.interfaces.tool import RiskLevel
from app.interfaces.tool import Tool, ToolResult
from app.interfaces.tool_provider import ProviderToolResult, ToolSpec
from app.tools.provider_registry import ProviderRegistry
from app.tools.router import DuplicateToolError, ToolRouter


class FakeProvider:
    def __init__(self) -> None:
        self.called: tuple[str, dict[str, object]] | None = None
        self.closed = False

    async def list_tools(self) -> list[ToolSpec]:
        return [ToolSpec("echo", "Devuelve texto.", {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]})]

    async def call_tool(self, name: str, arguments: dict[str, object]) -> ProviderToolResult:
        self.called = (name, arguments)
        return ProviderToolResult(success=True, output={"text": arguments["text"]})

    async def close(self) -> None:
        self.closed = True


class CollisionTool(Tool):
    name = "mcp__echo"
    description = ""
    risk_level = RiskLevel.SAFE
    input_schema = {}

    async def execute(self, **kwargs: object) -> ToolResult:
        return ToolResult(success=True)


@pytest.mark.asyncio
async def test_provider_tools_are_prefixed_and_routed() -> None:
    router = ToolRouter()
    provider = FakeProvider()
    registry = ProviderRegistry(router)
    registry.add("local", provider)

    await registry.refresh()
    result = await router.execute("local__echo", {"text": "hola"})

    assert result.success is True
    assert result.output == {"text": "hola"}
    assert provider.called == ("echo", {"text": "hola"})


@pytest.mark.asyncio
async def test_unknown_provider_risk_defaults_to_confirmation_level() -> None:
    router = ToolRouter()
    registry = ProviderRegistry(router)
    registry.add("mcp", FakeProvider())
    await registry.refresh()

    assert router.get("mcp__echo").risk_level == RiskLevel.MEDIUM


@pytest.mark.asyncio
async def test_provider_tool_name_collision_is_rejected() -> None:
    router = ToolRouter()
    registry = ProviderRegistry(router)
    registry.add("mcp", FakeProvider())
    await registry.refresh()
    router.unregister("mcp__echo")
    registry._registered.clear()
    router.register(CollisionTool())

    with pytest.raises(DuplicateToolError):
        await registry.refresh()


def test_redaction_is_recursive() -> None:
    from app.security.redaction import redact_sensitive

    source = {"api_key": "no-log", "nested": [{"Authorization": "Bearer no-log"}], "normal": "ok"}
    assert redact_sensitive(source) == {"api_key": "[REDACTED]", "nested": [{"Authorization": "[REDACTED]"}], "normal": "ok"}
    assert source["api_key"] == "no-log"
