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
from app.tools.memory import DeleteNoteTool, ListNotesTool, ReadNoteTool, SaveNoteTool, SearchNotesTool
from app.tools.opencode_bridge import OpenCodeCancelTool, OpenCodeLogTool, OpenCodeStartTool, OpenCodeStatusTool
from app.opencode.manager import OpenCodeManager
from app.tools.plugin_loader import load_plugins
from app.tools.postgresql_install import InstallPostgreSQLTool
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
        InstallPostgreSQLTool(),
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
        DeleteNoteTool(vault),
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
    estÃ¡n instalados â€” si no, devuelven tupla vacÃ­a (degradaciÃ³n graciosa)."""
    try:
        from app.tools.web_research import ResearchTool, WebFetchTool, WebSearchTool
        return (WebSearchTool(), WebFetchTool(), ResearchTool())
    except ImportError:
        return ()


def _coworking_tools(policy: FileAccessPolicy, workspace: Path) -> tuple[Tool, ...]:
    """Tools de coworking (Etapa 4 â€” Second Brain 5.0): generar documentos
    (PDF/Word/Excel/HTML) e imÃ¡genes con IA. Requieren fpdf2, python-docx,
    openpyxl â€” si no estÃ¡n instalados, tupla vacÃ­a (mismo patrÃ³n que
    `_web_tools`/`_google_tools`)."""
    try:
        from app.tools.documents import GenerarDocumentoTool, GenerarImagenTool
        from app.tools.document_edit import EditDocumentTool, ReadDocumentTool
        return (
            GenerarDocumentoTool(policy, workspace),
            GenerarImagenTool(policy, workspace),
            ReadDocumentTool(policy),
            EditDocumentTool(policy),
        )
    except ImportError:
        return ()


def _code_tools(workspace: Path) -> tuple[Tool, ...]:
    """Ejecutar cÃ³digo + preview con servidor y captura (coworking de
    programaciÃ³n). Solo stdlib + Edge headless opcional: siempre disponible."""
    from app.tools.code_runner import build_code_tools
    return build_code_tools(workspace)


def _google_tools(credentials_path: Path, token_path: Path, policy: FileAccessPolicy | None = None) -> tuple[Tool, ...]:
    """Tools de Gmail/Calendar. Solo disponibles si las librerÃ­as de Google
    estÃ¡n instaladas (`pip install -e ".[google]"`) â€” si no, tupla vacÃ­a,
    mismo patrÃ³n que `_web_tools`. La autenticaciÃ³n en sÃ­ (que exige
    `credentials.json` y, la primera vez, un navegador) NO corre acÃ¡: cada
    tool la resuelve lazy en su primer `execute()` real, asÃ­ que
    registrarlas nunca bloquea el arranque ni requiere que el usuario ya
    haya completado el consentimiento OAuth."""
    try:
        from app.tools.calendar import CreateEventTool, DeleteEventTool, ListEventsTool
        from app.tools.gmail import ReadEmailTool, SearchEmailTool, SendEmailTool
        from app.tools.gmail_manage import AuthorizeGmailTool, GmailDraftTool, GmailMailboxTool
    except ImportError:
        return ()
    return (
        SearchEmailTool(credentials_path, token_path),
        ReadEmailTool(credentials_path, token_path),
        SendEmailTool(credentials_path, token_path, policy=policy),
        AuthorizeGmailTool(credentials_path, token_path),
        GmailDraftTool(credentials_path, token_path, policy=policy),
        GmailMailboxTool(credentials_path, token_path),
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
    ya existe un mecanismo real de confirmaciÃ³n, asÃ­ que un usuario que las
    necesite puede habilitarlas explÃ­citamente con `include_blocked=True`
    (`ENABLE_BLOCKED_TOOLS=true` en `.env`) â€” de todas formas
    `PermissionManager` seguirÃ¡ pidiendo confirmaciÃ³n en cada uso.

    `knowledge` (Fase 2 de Second Brain) es opcional: con una
    `KnowledgeServices` construida se agregan `ingerir_documento`,
    `consultar_memoria`, `explorar_grafo` y `ver_fuentes`; sin ella el
    registro queda idÃ©ntico al de antes. Las tools de conocimiento reciben
    la MISMA `FileAccessPolicy` que las de archivos â€” indexar es leer, y
    leer fuera de los directorios permitidos sigue prohibido.

    `workspace_path`/`event_bus` son opcionales (Fase F: GitTool/TestRunnerTool)
    â€” sin `workspace_path` cae al directorio actual (`Path.cwd()`, mismo
    default que ya usaba `file_policy`); sin `event_bus`, `git.commit_created`/
    `test.finished` simplemente no se publican (mismo patrÃ³n opcional que
    `ToolRouter(event_bus=None)`).

    `google_credentials_path`/`google_token_path` (Gmail/Calendar) tambiÃ©n
    son opcionales, con el mismo default que `Settings` â€” las tools se
    registran igual sin ellos configurados; reciÃ©n fallan (con un mensaje
    claro) si de verdad se usan sin `credentials.json` presente.
    """
    policy = file_policy or FileAccessPolicy((Path.cwd(), vault._vault_path))
    workspace = workspace_path or Path.cwd()
    google_creds = google_credentials_path or Path("credentials.json")
    google_token = google_token_path or Path("data/google_token.json")
    policy = policy.protecting(google_creds, google_token)
    todas = (
        _base_tools(policy, workspace, event_bus)
        + _memory_tools(vault)
        + _automation_tools(vault)
        + _web_tools()
        + _google_tools(google_creds, google_token, policy)
        + _coworking_tools(policy, workspace)
        + _code_tools(workspace)
    )
    from app.tools.image_edit import EditarImagenTool
    image_edit = EditarImagenTool(policy, workspace)
    todas += (image_edit,)
    from app.memory.brain import ObsidianBrain
    from app.tools.brain import BrainStatusTool, OpenBrainTool
    from app.tools.integrations import IntegrationStatusTool
    from app.integrations.outlook import OutlookClient
    from app.tools.outlook import build_outlook_tools
    brain = ObsidianBrain(vault)
    todas += (BrainStatusTool(brain), OpenBrainTool(brain),
              IntegrationStatusTool(workspace, brain, google_creds, google_token)) + build_outlook_tools(OutlookClient(workspace))

    # opencode (Fase 13+): trabajador autÃ³nomo para ingenierÃ­a de software
    if opencode_manager is not None:
        todas = todas + (
            OpenCodeStartTool(opencode_manager),
            OpenCodeStatusTool(opencode_manager),
            OpenCodeCancelTool(opencode_manager),
            OpenCodeLogTool(opencode_manager),
        )

    # WhatsApp (Etapa 3 â€” Second Brain 5.0): puente real por Node/Baileys.
    # `whatsapp=None` deja el registro idÃ©ntico al de antes (tests y caminos
    # que no necesitan el puente). Las tools igual se degradan con mensajes
    # claros si node/bridge.js no estÃ¡n disponibles.
    if whatsapp is not None:
        todas = todas + build_whatsapp_tools(whatsapp, policy, workspace)

    # Second Brain (Fase 2): las tools de conocimiento solo existen si la
    # capa estÃ¡ construida. `knowledge=None` deja el registro exactamente
    # como estaba antes de esta fase â€” Ãºtil en tests y en cualquier camino
    # que no necesite memoria.
    if knowledge is not None:
        todas = todas + build_knowledge_tools(knowledge, policy)

    plugin_dir = workspace / "plugins"
    plugin_tools = load_plugins(plugin_dir)
    todas = tuple(todas) + tuple(plugin_tools)

    if include_blocked:
        return {tool.name: tool for tool in todas}
    return {tool.name: tool for tool in todas if tool.risk_level != RiskLevel.BLOCKED}

