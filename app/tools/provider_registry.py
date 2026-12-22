"""Adaptadores para exponer proveedores de tools al router existente."""

from __future__ import annotations

from typing import Any

from app.interfaces.tool import Tool, ToolResult
from app.interfaces.tool_provider import ToolProvider, ToolSpec
from app.tools.router import DuplicateToolError, ToolRouter


class ProviderBackedTool(Tool):
    def __init__(self, provider_name: str, provider: ToolProvider, spec: ToolSpec) -> None:
        self.name = f"{provider_name}__{spec.name}"
        self.description = spec.description
        self.risk_level = spec.risk_level
        self.input_schema = spec.input_schema
        self._provider = provider
        self._source_name = spec.name

    async def execute(self, **kwargs: Any) -> ToolResult:
        result = await self._provider.call_tool(self._source_name, kwargs)
        if result.success:
            return ToolResult(success=True, output=result.output)
        return ToolResult(success=False, error=result.error or "El proveedor no pudo ejecutar la herramienta.")


class ProviderRegistry:
    """Descubre herramientas y las registra con un prefijo estable por proveedor."""

    def __init__(self, router: ToolRouter) -> None:
        self._router = router
        self._providers: dict[str, ToolProvider] = {}
        self._registered: set[str] = set()

    def add(self, name: str, provider: ToolProvider) -> None:
        if not name or "__" in name:
            raise ValueError("El nombre del proveedor debe ser no vac\u00edo y no contener '__'.")
        if name in self._providers:
            raise ValueError(f"El proveedor '{name}' ya fue registrado.")
        self._providers[name] = provider

    async def refresh(self) -> None:
        for provider_name, provider in self._providers.items():
            for spec in await provider.list_tools():
                adapted = ProviderBackedTool(provider_name, provider, spec)
                if adapted.name in self._registered:
                    continue
                if self._router.has(adapted.name):
                    raise DuplicateToolError(f"Colisi\u00f3n de herramienta del proveedor: {adapted.name}")
                self._router.register(adapted)
                self._registered.add(adapted.name)

    async def close(self) -> None:
        for provider in self._providers.values():
            await provider.close()
