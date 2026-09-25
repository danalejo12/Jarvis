from __future__ import annotations

from pathlib import Path

from app.application.events import EventBus
from app.interfaces.tool import RiskLevel, Tool
from app.knowledge.services import KnowledgeServices
from app.memory.vault import ObsidianVault
from app.security.file_policy import FileAccessPolicy
from app.tools.apps import CloseAppTool, ListRunningAppsTool, OpenAppTool
from app.tools.ask_user import AskUserTool
from app.tools.automation import CreateAutomationTool, EditAutomationTool, ListAutomationsTool, ToggleAutomationTool
from app.tools.files import (
    CreateDirectoryTool,
    DeleteDirectoryTool,
    DeleteFileTool,
    FindFolderTool,
    ListDirectoryTool,
    MoveFileTool,
    ReadFileTool,
    WriteFileTool,
)
from app.tools.git import GitTool
from app.tools.knowledge import build_knowledge_tools
from app.tools.memory import ListNotesTool, ReadNoteTool, SaveNoteTool, SearchNotesTool
from app.tools.opencode_bridge import OpenCodeCancelTool, OpenCodeLogTool, OpenCodeStartTool, OpenCodeStatusTool
from app.opencode.manager import OpenCodeManager
from app.tools.plugin_loader import load_plugins
from app.tools.startup import StartupControlTool
from app.tools.system import SystemInfoTool
from app.tools.terminal import RunCommandTool
from app.tools.test_runner import TestRunnerTool
from app.tools.windows import ListWindowsTool, WindowActionTool
from app.whatsapp.service import WhatsAppBridgeService
from app.whatsapp.tools import build_whatsapp_tools


def _base_tools(file_policy: FileAccessPolicy, workspace_path: Path, event_bus: EventBus | None) -> tuple[Tool, ...]:
    return (
        OpenAppTool(),
        CloseAppTool(),
        ListRunningAppsTool(),
        ListWindowsTool(),
        WindowActionTool(),
        ReadFileTool(file_policy),
        WriteFileTool(file_policy),
        DeleteFileTool(file_policy),
        CreateDirectoryTool(file_policy),
        DeleteDirectoryTool(file_policy),
        MoveFileTool(file_policy),
        ListDirectoryTool(file_policy),
        FindFolderTool(file_policy),
        SystemInfoTool(),
        RunCommandTool(),
        GitTool(file_policy, workspace_path, event_bus=event_bus),
        TestRunnerTool(file_policy, workspace_path, event_bus=event_bus),
        StartupControlTool(),
        AskUserTool(),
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
        EditAutomationTool(vault),
        ListAutomationsTool(vault),
        ToggleAutomationTool(vault),
    )


def _web_tools() -> tuple[Tool, ...]:
    """Tools de web research. Solo disponibles si httpx/duckduckgo_search
    están instalados — si no, devuelven tupla vacía (degradación graciosa)."""
    try:
        from app.tools.web_research import ResearchTool, WebFetchTool, WebSearchTool
        return (WebSearchTool(), WebFetchTool(), ResearchTool())
    except ImportError:
        return ()


def _coworking_tools(policy: FileAccessPolicy, workspace: Path) -> tuple[Tool, ...]:
    """Tools de coworking (Etapa 4 — Second Brain 5.0): generar documentos
    (PDF/Word/Excel/HTML) e imágenes con IA. Requieren fpdf2, python-docx,
    openpyxl — si no están instalados, tupla vacía (mismo patrón que
    `_web_tools`/`_google_tools`)."""
    try:
        from app.tools.documents import GenerarDocumentoTool, GenerarImagenTool
        return (
            GenerarDocumentoTool(policy, workspace),
            GenerarImagenTool(policy, workspace),
        )
    except ImportError:
        return ()


def _google_tools(credentials_path: Path, token_path: Path) -> tuple[Tool, ...]:
    """Tools de Gmail/Calendar. Solo disponibles si las librerías de Google
    están instaladas (`pip install -e ".[google]"`) — si no, tupla vacía,
    mismo patrón que `_web_tools`. La autenticación en sí (que exige
    `credentials.json` y, la primera vez, un navegador) NO corre acá: cada
    tool la resuelve lazy en su primer `execute()` real, así que
    registrarlas nunca bloquea el arranque ni requiere que el usuario ya
    haya completado el consentimiento OAuth."""
    try:
        from app.tools.calendar import CreateEventTool, DeleteEventTool, ListEventsTool
        from app.tools.gmail import ReadEmailTool, SearchEmailTool, SendEmailTool
    except ImportError:
        return ()
    return (
        SearchEmailTool(credentials_path, token_path),
        ReadEmailTool(credentials_path, token_path),
        SendEmailTool(credentials_path, token_path),
        ListEventsTool(credentials_path, token_path),
        CreateEventTool(credentials_path, token_path),
        DeleteEventTool(credentials_path, token_path),
    )


def build_tool_registry(
    vault: ObsidianVault,
    include_blocked: bool = False,
    file_policy: FileAccessPolicy | None = None,
    workspace_path: Path | None = None,
    event_bus: EventBus | None = None,
    knowledge: KnowledgeServices | None = None,
    google_credentials_path: Path | None = None,
    google_token_path: Path | None = None,
    opencode_manager: OpenCodeManager | None = None,
    whatsapp: "WhatsAppBridgeService | None" = None,
) -> dict[str, Tool]:
    """Construye el registro de tools que `JarvisCore` expone al LLM.

    Las tools con `risk_level == RiskLevel.BLOCKED` (ej. `RunCommandTool`)
    quedan excluidas por defecto ("bloqueada por defecto", tal como ya
    documentaba `RiskLevel` desde la Fase 1). Con `PermissionManager` (Fase 5)
    ya existe un mecanismo real de confirmación, así que un usuario que las
    necesite puede habilitarlas explícitamente con `include_blocked=True`
    (`ENABLE_BLOCKED_TOOLS=true` en `.env`) — de todas formas
    `PermissionManager` seguirá pidiendo confirmación en cada uso.

    `knowledge` (Fase 2 de Second Brain) es opcional: con una
    `KnowledgeServices` construida se agregan `ingerir_documento`,
    `consultar_memoria`, `explorar_grafo` y `ver_fuentes`; sin ella el
    registro queda idéntico al de antes. Las tools de conocimiento reciben
    la MISMA `FileAccessPolicy` que las de archivos — indexar es leer, y
    leer fuera de los directorios permitidos sigue prohibido.

    `workspace_path`/`event_bus` son opcionales (Fase F: GitTool/TestRunnerTool)
    — sin `workspace_path` cae al directorio actual (`Path.cwd()`, mismo
    default que ya usaba `file_policy`); sin `event_bus`, `git.commit_created`/
    `test.finished` simplemente no se publican (mismo patrón opcional que
    `ToolRouter(event_bus=None)`).

    `google_credentials_path`/`google_token_path` (Gmail/Calendar) también
    son opcionales, con el mismo default que `Settings` — las tools se
    registran igual sin ellos configurados; recién fallan (con un mensaje
    claro) si de verdad se usan sin `credentials.json` presente.
    """
    policy = file_policy or FileAccessPolicy((Path.cwd(), vault._vault_path))
    workspace = workspace_path or Path.cwd()
    google_creds = google_credentials_path or Path("credentials.json")
    google_token = google_token_path or Path("data/google_token.json")
    todas = (
        _base_tools(policy, workspace, event_bus)
        + _memory_tools(vault)
        + _automation_tools(vault)
        + _web_tools()
        + _google_tools(google_creds, google_token)
        + _coworking_tools(policy, workspace)
    )

    # opencode (Fase 13+): trabajador autónomo para ingeniería de software
    if opencode_manager is not None:
        todas = todas + (
            OpenCodeStartTool(opencode_manager),
            OpenCodeStatusTool(opencode_manager),
            OpenCodeCancelTool(opencode_manager),
            OpenCodeLogTool(opencode_manager),
        )

    # WhatsApp (Etapa 3 — Second Brain 5.0): puente real por Node/Baileys.
    # `whatsapp=None` deja el registro idéntico al de antes (tests y caminos
    # que no necesitan el puente). Las tools igual se degradan con mensajes
    # claros si node/bridge.js no están disponibles.
    if whatsapp is not None:
        todas = todas + build_whatsapp_tools(whatsapp)

    # Second Brain (Fase 2): las tools de conocimiento solo existen si la
    # capa está construida. `knowledge=None` deja el registro exactamente
    # como estaba antes de esta fase — útil en tests y en cualquier camino
    # que no necesite memoria.
    if knowledge is not None:
        todas = todas + build_knowledge_tools(knowledge, policy)

    plugin_dir = workspace / "plugins"
    plugin_tools = load_plugins(plugin_dir)
    todas = tuple(todas) + tuple(plugin_tools)

    if include_blocked:
        return {tool.name: tool for tool in todas}
    return {tool.name: tool for tool in todas if tool.risk_level != RiskLevel.BLOCKED}
