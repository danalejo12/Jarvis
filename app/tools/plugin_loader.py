from __future__ import annotations

import importlib.util
import logging
from pathlib import Path
from typing import Any

from app.interfaces.tool import Tool, ToolResult

log = logging.getLogger(__name__)

_PLUGINS_DIR = Path("plugins")


class PluginTool(Tool):
    """Wrapper that adapts a plugin's execute function to the Tool interface."""

    def __init__(self, name: str, description: str, risk_level: Any, schema: dict, executor: Any) -> None:
        self.name = name
        self.description = description
        self.risk_level = risk_level
        self.input_schema = schema
        self._executor = executor

    async def execute(self, **kwargs: Any) -> ToolResult:
        try:
            result = self._executor(**kwargs)
            if hasattr(result, "__await__"):
                result = await result
            return ToolResult(success=True, output=str(result))
        except Exception as exc:
            return ToolResult(success=False, error=str(exc))


def load_plugins(plugin_dir: Path | None = None) -> list[Tool]:
    """Descubre y carga plugins de herramientas desde un directorio.

    Cada plugin es un archivo Python con:
      - TOOL_NAME: str
      - TOOL_DESCRIPTION: str
      - TOOL_RISK_LEVEL: RiskLevel (opcional, default LOW)
      - TOOL_INPUT_SCHEMA: dict (opcional, default {})
      - execute(**kwargs) -> str

    Returns:
        Lista de Tool instances cargadas exitosamente.
    """
    directory = plugin_dir or _PLUGINS_DIR
    if not directory.is_dir():
        log.debug("[Plugins] Directorio no encontrado: %s", directory)
        return []

    tools: list[Tool] = []
    for py_file in sorted(directory.glob("*.py")):
        if py_file.name.startswith("_"):
            continue
        try:
            tool = _load_single_plugin(py_file)
            if tool is not None:
                tools.append(tool)
                log.info("[Plugins] Cargada: %s", tool.name)
        except Exception as exc:
            log.warning("[Plugins] Error cargando %s: %s", py_file.name, exc)

    if tools:
        log.info("[Plugins] %d plugin(es) cargado(s)", len(tools))
    return tools


def _load_single_plugin(path: Path) -> Tool | None:
    spec = importlib.util.spec_from_file_location(path.stem, path)
    if spec is None or spec.loader is None:
        return None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    name = getattr(module, "TOOL_NAME", None)
    description = getattr(module, "TOOL_DESCRIPTION", None)
    executor = getattr(module, "execute", None)

    if not name or not description or not executor:
        log.warning("[Plugins] %s falta TOOL_NAME, TOOL_DESCRIPTION o execute()", path.name)
        return None

    from app.interfaces.tool import RiskLevel
    risk_level = getattr(module, "TOOL_RISK_LEVEL", RiskLevel.LOW)
    schema = getattr(module, "TOOL_INPUT_SCHEMA", {})

    return PluginTool(
        name=name,
        description=description,
        risk_level=risk_level,
        schema=schema,
        executor=executor,
    )
