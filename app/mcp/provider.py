"""Cliente MCP stdio con cierre expl\u00edcito, timeout y reintento acotado."""

from __future__ import annotations

import asyncio
import os
from contextlib import AsyncExitStack
from typing import Any

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

from app.interfaces.tool import RiskLevel
from app.interfaces.tool_provider import ProviderToolResult, ToolSpec
from app.mcp.config import MCPServerConfig


class MCPProviderError(RuntimeError):
    pass


class MCPToolProvider:
    """Un servidor MCP se considera no confiable: sus resultados se etiquetan."""

    def __init__(self, config: MCPServerConfig) -> None:
        self._config = config
        self._stack: AsyncExitStack | None = None
        self._session: ClientSession | None = None
        self._tools: list[ToolSpec] | None = None
        self._lock = asyncio.Lock()

    async def list_tools(self) -> list[ToolSpec]:
        await self._ensure_connected()
        if self._tools is None:
            assert self._session is not None
            response = await self._with_retry(lambda: self._session.list_tools())
            self._tools = [
                ToolSpec(
                    name=tool.name,
                    description=tool.description or "Herramienta MCP externa.",
                    input_schema=tool.input_schema,
                    # MCP no expresa el riesgo de manera fiable: seguro por defecto exige confirmaci\u00f3n.
                    risk_level=RiskLevel.MEDIUM,
                )
                for tool in response.tools
            ]
        return list(self._tools)

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> ProviderToolResult:
        await self._ensure_connected()
        assert self._session is not None
        response = await self._with_retry(
            lambda: self._session.call_tool(name, arguments, read_timeout_seconds=self._config.timeout_seconds)
        )
        content = [item.model_dump(mode="json", by_alias=True) for item in getattr(response, "content", [])]
        output: dict[str, Any] = {"untrusted": True, "content": content}
        structured = getattr(response, "structured_content", None)
        if structured is not None:
            output["structured_content"] = structured
        is_error = bool(getattr(response, "is_error", False))
        if is_error:
            return ProviderToolResult(False, error="El servidor MCP report\u00f3 un error.", metadata={"untrusted": True})
        return ProviderToolResult(True, output=output, metadata={"untrusted": True})

    async def close(self) -> None:
        async with self._lock:
            if self._stack is not None:
                await self._stack.aclose()
            self._stack = None
            self._session = None
            self._tools = None

    async def _ensure_connected(self) -> None:
        if self._session is not None:
            return
        async with self._lock:
            if self._session is not None:
                return
            stack = AsyncExitStack()
            try:
                params = StdioServerParameters(
                    command=self._config.command,
                    args=list(self._config.args),
                    env=_safe_process_environment(self._config.env),
                    cwd=self._config.cwd,
                )
                read_stream, write_stream = await stack.enter_async_context(stdio_client(params))
                session = await stack.enter_async_context(ClientSession(read_stream, write_stream))
                await asyncio.wait_for(session.initialize(), timeout=self._config.timeout_seconds)
            except Exception as exc:  # el proceso remoto puede fallar antes de negociar MCP
                await stack.aclose()
                raise MCPProviderError(f"No se pudo conectar al servidor MCP '{self._config.name}'.") from exc
            self._stack = stack
            self._session = session

    async def _with_retry(self, operation: Any) -> Any:
        for attempt in range(self._config.retries + 1):
            try:
                return await asyncio.wait_for(operation(), timeout=self._config.timeout_seconds)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                if attempt >= self._config.retries:
                    raise MCPProviderError(f"El servidor MCP '{self._config.name}' no respondi\u00f3 correctamente.") from exc
                await self.close()
                await self._ensure_connected()
        raise AssertionError("El bucle de reintento siempre retorna o lanza.")


def _safe_process_environment(configured: dict[str, str] | None) -> dict[str, str]:
    """Entrega solo lo imprescindible para ejecutar el proceso y lo declarado."""
    inherited = ("PATH", "PATHEXT", "SYSTEMROOT", "COMSPEC", "TEMP", "TMP")
    environment = {key: os.environ[key] for key in inherited if key in os.environ}
    environment.update(configured or {})
    return environment
