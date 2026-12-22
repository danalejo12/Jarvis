"""Contrato as\u00edncrono para cat\u00e1logos de herramientas externas o locales."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol

from app.interfaces.tool import RiskLevel


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    input_schema: dict[str, Any]
    risk_level: RiskLevel = RiskLevel.MEDIUM


@dataclass(frozen=True)
class ProviderToolResult:
    success: bool
    output: Any = None
    error: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


class ToolProvider(Protocol):
    """Un proveedor no ejecuta acciones sin pasar por el ToolRouter."""

    async def list_tools(self) -> list[ToolSpec]: ...

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> ProviderToolResult: ...

    async def close(self) -> None: ...
