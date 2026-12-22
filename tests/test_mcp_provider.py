from __future__ import annotations

import sys
from pathlib import Path

import pytest

from app.mcp.config import MCPConfigurationError, MCPServerConfig, load_mcp_servers
from app.mcp.provider import MCPToolProvider
from app.mcp.provider import _safe_process_environment


@pytest.mark.asyncio
async def test_mcp_stdio_discovers_and_calls_a_real_fixture_server() -> None:
    fixture = Path(__file__).parent / "fixtures" / "mcp_echo_server.py"
    provider = MCPToolProvider(MCPServerConfig("fixture", sys.executable, (str(fixture),), timeout_seconds=10))
    try:
        specs = await provider.list_tools()
        result = await provider.call_tool("echo", {"text": "hola"})
    finally:
        await provider.close()

    assert [spec.name for spec in specs] == ["echo"]
    assert specs[0].risk_level.name == "MEDIUM"
    assert result.success is True
    assert result.output["untrusted"] is True
    assert result.output["content"][0]["text"] == "eco:hola"


def test_mcp_configuration_resolves_environment_references(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MCP_TEST_TOKEN", "secret")
    path = tmp_path / "mcp.json"
    path.write_text('{"servers":[{"name":"files","command":"python","env":{"TOKEN":"${MCP_TEST_TOKEN}"}}]}', encoding="utf-8")

    config = load_mcp_servers(path)[0]

    assert config.env == {"TOKEN": "secret"}


def test_mcp_configuration_rejects_missing_environment_reference(tmp_path: Path) -> None:
    path = tmp_path / "mcp.json"
    path.write_text('{"servers":[{"name":"files","command":"python","env":{"TOKEN":"${MISSING_TOKEN}"}}]}', encoding="utf-8")

    with pytest.raises(MCPConfigurationError, match="MISSING_TOKEN"):
        load_mcp_servers(path)


def test_mcp_process_environment_does_not_forward_unrelated_secrets(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("UNRELATED_SECRET", "do-not-forward")
    environment = _safe_process_environment({"EXPLICIT_TOKEN": "allowed"})

    assert environment["EXPLICIT_TOKEN"] == "allowed"
    assert "UNRELATED_SECRET" not in environment
