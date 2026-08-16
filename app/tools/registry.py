from __future__ import annotations

from app.interfaces.tool import RiskLevel, Tool
from app.memory.vault import ObsidianVault
from app.tools.apps import CloseAppTool, ListRunningAppsTool, OpenAppTool
from app.tools.automation import CreateAutomationTool, ListAutomationsTool, ToggleAutomationTool
from app.tools.files import ListDirectoryTool, ReadFileTool, WriteFileTool
from app.tools.memory import ListNotesTool, ReadNoteTool, SaveNoteTool, SearchNotesTool
from app.tools.system import SystemInfoTool
from app.tools.terminal import RunCommandTool
from app.tools.windows import ListWindowsTool, WindowActionTool


def _base_tools() -> tuple[Tool, ...]:
    return (
        OpenAppTool(),
        CloseAppTool(),
        ListRunningAppsTool(),
        ListWindowsTool(),
        WindowActionTool(),
        ReadFileTool(),
        WriteFileTool(),
        ListDirectoryTool(),
        SystemInfoTool(),
        RunCommandTool(),
    )


def _memory_tools(vault: ObsidianVault) -> tuple[Tool, ...]:
    return (
        SaveNoteTool(vault),
        ReadNoteTool(vault),
        ListNotesTool(vault),
        SearchNotesTool(vault),
    )


def _automation_tools(vault: ObsidianVault) -> tuple[Tool, ...]:
    return (
        CreateAutomationTool(vault),
        ListAutomationsTool(vault),
        ToggleAutomationTool(vault),
    )


def build_tool_registry(vault: ObsidianVault, include_blocked: bool = False) -> dict[str, Tool]:
    """Construye el registro de tools que `JarvisCore` expone al LLM.

    Las tools con `risk_level == RiskLevel.BLOCKED` (ej. `RunCommandTool`)
    quedan excluidas por defecto ("bloqueada por defecto", tal como ya
    documentaba `RiskLevel` desde la Fase 1). Con `PermissionManager` (Fase 5)
    ya existe un mecanismo real de confirmación, así que un usuario que las
    necesite puede habilitarlas explícitamente con `include_blocked=True`
    (`ENABLE_BLOCKED_TOOLS=true` en `.env`) — de todas formas
    `PermissionManager` seguirá pidiendo confirmación en cada uso.
    """
    todas = _base_tools() + _memory_tools(vault) + _automation_tools(vault)
    if include_blocked:
        return {tool.name: tool for tool in todas}
    return {tool.name: tool for tool in todas if tool.risk_level != RiskLevel.BLOCKED}
