from __future__ import annotations

import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import dotenv_values, load_dotenv


def _project_root() -> Path:
    if getattr(sys, "frozen", False):
        # Empaquetado con PyInstaller (Fase 12 Definitiva): sys.executable
        # es JARVIS.exe. .env/data/JARVIS_VAULT deben vivir junto al .exe
        # (editables por el usuario), no dentro del bundle temporal
        # (_MEIPASS) que PyInstaller descomprime en cada arranque.
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[2]


PROJECT_ROOT = _project_root()


@dataclass(frozen=True)
class Settings:
    llm_provider: str
    model: str
    google_api_key: str = field(repr=False)
    groq_api_key: str = field(repr=False)
    openrouter_api_key: str = field(repr=False)
    anthropic_api_key: str = field(repr=False)
    openai_api_key: str = field(repr=False)
    openai_model: str
    nvidia_api_key: str = field(repr=False)
    nvidia_model: str
    nvidia_base_url: str
    ollama_enabled: bool
    ollama_model: str
    ollama_base_url: str
    ai_cost_mode: str

    obsidian_vault_path: Path
    workspace_path: Path
    documents_allowed_paths: tuple[Path, ...]

    stt_provider: str
    tts_provider: str
    tts_voice: str
    wake_word: str
    push_to_talk_key: str
    stt_model: str
    stt_language: str

    confirm_medium_risk: bool
    enable_blocked_tools: bool

    automation_check_interval_seconds: int
    timezone: str
    automation_run_on_first_check: bool

    debug: bool

    database_path: Path
    log_dir: Path
    log_level: str

    # Fase 12 Definitiva (Desktop): autostart NO vive acá — winreg
    # (app/core/autostart.py) ya es la única fuente de verdad, para no
    # tener dos lugares que puedan desincronizarse.
    minimize_to_tray: bool
    global_hotkey: str
    # Fase E (Desktop Access): puerto loopback para el mecanismo de
    # instancia única (app/core/single_instance.py) — configurable por si
    # 48765 choca con otra cosa en la máquina del usuario, no porque haga
    # falta variarlo normalmente.
    desktop_ipc_port: int
    start_minimized: bool
    # Sprint de Reliability: cuánto espera PermissionManager.authorize() una
    # respuesta real de confirmación (consola/GUI) antes de tratarla como
    # denegada — sin esto, una tool MEDIUM/HIGH sin responder colgaba la
    # sesión entera para siempre (nunca lo intentaba, nunca fallaba).
    confirmation_timeout_seconds: float = 120.0

    headroom_enabled: bool = True

    # Agente: cuántas rondas de herramientas puede encadenar un turno antes
    # de pedirle al modelo un cierre, y cuánto puede durar una tarea larga.
    max_tool_iterations: int = 25
    # Modelo del proveedor primario para tareas largas (plan, pasos y
    # verificación). Vacío = el mismo modelo que el chat.
    agent_model: str = ""
    task_timeout_seconds: float = 1800.0

    telegram_bot_token: str = ""
    telegram_allowed_users: tuple[int, ...] = ()

    # Second Brain (Fase 1). Ambos con default para no romper a nadie que ya
    # construya `Settings` a mano (ej. tests/test_main_launcher.py).
    #
    # `memory_semantic_enabled`: activa embeddings locales para la búsqueda
    # en memoria. Apagado por defecto a propósito — cargar el modelo cuesta
    # cientos de MB y varios segundos de arranque, y la búsqueda por palabra
    # clave sigue funcionando sin él.
    #
    # `active_project`: proyecto cuyo contexto se inyecta al system prompt
    # (`ProjectMemory.context_prompt`). Vacío = ningún bloque de proyecto,
    # que es exactamente el comportamiento anterior a esta fase.
    memory_semantic_enabled: bool = False
    active_project: str = ""
    learning_enabled: bool = False
    ollama_allow_external_fallback: bool = False

    # Voice Intelligence (Fase 5): con esto en true, la GUI prende la
    # escucha continua (el mismo modo del botón de micrófono — sin wake
    # word repetida entre turnos, ver `JarvisWindow._wake_word_loop`) apenas
    # arranca, en vez de que el usuario tenga que activarla a mano cada
    # sesión. Default false para no sorprender a nadie con el micrófono
    # abierto sin haberlo pedido explícitamente.
    voice_auto_listen: bool = False

    # Cámara (visión): con esto en true se registra `analizar_camara`, que
    # toma una foto con la webcam y la analiza con el modelo con visión.
    # Default false: JARVIS no tiene acceso a la cámara salvo que lo pidas
    # explícitamente, y aun activada cada foto pide confirmación (HIGH).
    # Requiere: pip install -e ".[vision]"
    camera_enabled: bool = False
    camera_index: int = 0

    # Catálogo de agentes especialistas (formato de agentes de Claude Code:
    # un .md por agente con frontmatter name/description). JARVIS los busca
    # con `buscar_especialista` y les encarga tareas con
    # `consultar_especialista`. Si la carpeta no existe, el catálogo está
    # vacío y las dos tools lo dicen.
    agents_catalog_path: Path = Path.home() / ".claude" / "agents"

    # Gmail + Google Calendar (opcional). `google_credentials_path` es el
    # OAuth client ID ("Desktop app") que se descarga de Google Cloud
    # Console — sin ese archivo, las tools de Gmail/Calendar informan
    # exactamente qué falta en vez de fallar oscuro. `google_token_path` es
    # donde se cachea el token después del primer consentimiento en
    # navegador — vive junto a jarvis.db en `data/` (ya en .gitignore), así
    # no hace falta una entrada nueva para no filtrarlo.
    google_credentials_path: Path = Path("credentials.json")
    google_token_path: Path = Path("data/google_token.json")

    # Pedido explícito: sin esto, `leer_archivo`/`listar_carpeta`/etc. y el
    # explorador de la GUI solo ven el workspace, el vault y
    # `DOCUMENTS_ALLOWED` — cualquier otra carpeta necesita su ruta exacta.
    # Con esto en true, cada unidad local es una raíz permitida (ver
    # `FileAccessPolicy.full_disk()`) para que JARVIS pueda ubicar y operar
    # sobre cualquier carpeta del equipo sin que el usuario tenga que
    # tipear la ruta completa. `.ssh`, System32, Program Files, AppData y
    # credenciales se siguen bloqueando siempre, incluso en este modo.
    # Default false: expandir el acceso a todo el disco es una decisión de
    # seguridad que el usuario tiene que tomar a propósito, no heredarla
    # por instalar la app.
    full_disk_access: bool = False

    # Servidor web (Etapa 2 — Second Brain 5.0): `python main.py --server`
    # levanta el dashboard en `http://<host>:<port>/`. Solo loopback por
    # defecto (el navegador corre en la misma máquina), configurable si se
    # quiere exponer; `server_autostart=true` registra el modo servidor en
    # "Inicio con Windows" en lugar de la ventana de escritorio, que es la
    # experiencia que pide esta fase.
    server_host: str = "127.0.0.1"
    server_port: int = 8642
    server_autostart: bool = True

    # WhatsApp (Etapa 3 — Second Brain 5.0): puerto local del bridge de
    # Node (`whatsapp/bridge.js` con Baileys). Las tools arrancan el bridge
    # de forma perezosa la primera vez que se usan (o las automatizaciones
    # que lo pidan) — este puerto es solo la boca por la que JARVIS habla
    # con el proceso Node en la misma máquina.
    whatsapp_bridge_port: int = 8650

    # MCP: JSON local con servidores stdio. Si no existe, no se inicia ning\u00fan
    # proceso externo. Las credenciales deben referenciar variables de entorno.
    mcp_config_path: Path = Path("config/mcp_servers.json")


def _resolve_path(raw: str) -> Path:
    path = Path(raw)
    if not path.is_absolute():
        path = PROJECT_ROOT / path
    return path


def _parse_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name, str(default)).strip().lower()
    if raw not in {"true", "false"}:
        raise ValueError(f"{name} debe ser true o false.")
    return raw == "true"


# Solo se usa si OLLAMA_MODEL no está definido: el modelo local se elige ahí y
# en ningún otro sitio (supervisor, scripts y agentes lo leen de esta variable).
DEFAULT_OLLAMA_MODEL = "mistral:latest"


def configured_ollama_model(env_file: Path | None = None) -> str:
    """OLLAMA_MODEL efectivo, sin volcar el resto de .env al entorno."""
    return (os.getenv("OLLAMA_MODEL")
            or dotenv_values(env_file or PROJECT_ROOT / ".env").get("OLLAMA_MODEL")
            or DEFAULT_OLLAMA_MODEL)


def load_settings(env_file: Path | None = None) -> Settings:
    """Carga la configuración desde variables de entorno / .env.

    No lanza si `.env` no existe: en ese caso se usan los valores por
    defecto, igual que documenta `.env.example`.
    """
    load_dotenv(dotenv_path=env_file or PROJECT_ROOT / ".env")

    llm_provider = os.getenv("LLM_PROVIDER", "google").strip().lower()
    if llm_provider not in {"google", "groq", "openrouter", "anthropic", "openai", "nvidia", "ollama"}:
        raise ValueError("LLM_PROVIDER invalido. Usa google, groq, openrouter, anthropic, openai, nvidia u ollama.")
    ai_cost_mode = os.getenv("AI_COST_MODE", "free_only").strip().lower()
    if ai_cost_mode not in {"free_only", "any"}:
        raise ValueError("AI_COST_MODE invalido. Usa free_only o any.")
    stt_provider = os.getenv("STT_PROVIDER", "local").strip().lower()
    tts_provider = os.getenv("TTS_PROVIDER", "edge").strip().lower()
    if stt_provider != "local" or tts_provider not in {"edge", "local"}:
        raise ValueError("Proveedor de voz invalido: STT_PROVIDER=local y TTS_PROVIDER=edge|local.")
    interval = int(os.getenv("AUTOMATION_CHECK_INTERVAL", "30"))
    if interval <= 0:
        raise ValueError("AUTOMATION_CHECK_INTERVAL debe ser mayor que cero.")
    # Sin JARVIS_TIMEZONE explícita, cae a UTC — Windows no expone un nombre
    # de zona IANA de forma confiable (el nombre localizado que da
    # `datetime.now().astimezone().tzinfo` varía por idioma del sistema y no
    # sirve para adivinar una zona), así que no se intenta adivinar.
    timezone_name = os.getenv("JARVIS_TIMEZONE", "UTC")
    if not re.fullmatch(r"[A-Za-z_+-]+(?:/[A-Za-z_+-]+)+|UTC", timezone_name):
        raise ValueError(f"JARVIS_TIMEZONE invalida: '{timezone_name}'. Usa una zona IANA, ej. America/Bogota.")
    documents_allowed_paths = tuple(
        _resolve_path(value.strip()) for value in os.getenv("DOCUMENTS_ALLOWED", "").split(";") if value.strip()
    )

    return Settings(
        llm_provider=llm_provider,
        model=os.getenv("MODEL", "gemini-flash-lite-latest"),
        google_api_key=os.getenv("GOOGLE_API_KEY", ""),
        groq_api_key=os.getenv("GROQ_API_KEY", ""),
        openrouter_api_key=os.getenv("OPENROUTER_API_KEY", ""),
        anthropic_api_key=os.getenv("ANTHROPIC_API_KEY", ""),
        openai_api_key=os.getenv("OPENAI_API_KEY", ""),
        # gpt-4o-mini: soporta tool calling + vision + JSON mode nativos
        # (documentación oficial de OpenAI), y es el modelo de menor costo
        # de la familia con esas tres capacidades — razonable como default
        # dado que JARVIS necesita tool_calling (Fase 9) y vision (Fase 11).
        # Configurable sin tocar código vía OPENAI_MODEL.
        openai_model=os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
        nvidia_api_key=os.getenv("NVIDIA_API_KEY", ""),
        nvidia_model=os.getenv("NVIDIA_MODEL", "meta/llama-3.3-70b-instruct"),
        nvidia_base_url=os.getenv("NVIDIA_BASE_URL", "https://integrate.api.nvidia.com/v1"),
        ollama_enabled=_parse_bool("OLLAMA_ENABLED", False),
        ollama_model=os.getenv("OLLAMA_MODEL", DEFAULT_OLLAMA_MODEL),
        ollama_base_url=os.getenv("OLLAMA_BASE_URL", "http://localhost:11434/v1"),
        ai_cost_mode=ai_cost_mode,
        obsidian_vault_path=_resolve_path(os.getenv("OBSIDIAN_VAULT_PATH", "./JARVIS_VAULT")),
        workspace_path=_resolve_path(os.getenv("WORKSPACE_PATH", ".")),
        documents_allowed_paths=documents_allowed_paths,
        stt_provider=stt_provider,
        tts_provider=tts_provider,
        tts_voice=os.getenv("TTS_VOICE", "es-MX-JorgeNeural"),
        wake_word=os.getenv("WAKE_WORD", "jarvis"),
        push_to_talk_key=os.getenv("PUSH_TO_TALK_KEY", "f9"),
        stt_model=os.getenv("STT_MODEL", "base"),
        stt_language=os.getenv("STT_LANGUAGE", "es"),
        confirm_medium_risk=_parse_bool("CONFIRM_MEDIUM_RISK", True),
        enable_blocked_tools=_parse_bool("ENABLE_BLOCKED_TOOLS", False),
        automation_check_interval_seconds=interval,
        timezone=timezone_name,
        automation_run_on_first_check=_parse_bool("AUTOMATION_RUN_ON_FIRST_CHECK", False),
        debug=_parse_bool("DEBUG", False),
        database_path=_resolve_path(os.getenv("DATABASE_PATH", "./data/jarvis.db")),
        log_dir=_resolve_path(os.getenv("LOG_DIR", "./logs")),
        log_level=os.getenv("LOG_LEVEL", "INFO").upper(),
        minimize_to_tray=_parse_bool("MINIMIZE_TO_TRAY", True),
        global_hotkey=os.getenv("GLOBAL_HOTKEY", "<ctrl>+<alt>+j"),
        desktop_ipc_port=int(os.getenv("DESKTOP_IPC_PORT", "48765")),
        start_minimized=_parse_bool("START_MINIMIZED", False),
        confirmation_timeout_seconds=float(os.getenv("CONFIRMATION_TIMEOUT_SECONDS", "120")),
        headroom_enabled=_parse_bool("HEADROOM_ENABLED", True),
        max_tool_iterations=max(1, int(os.getenv("MAX_TOOL_ITERATIONS", "25"))),
        agent_model=os.getenv("AGENT_MODEL", "").strip(),
        task_timeout_seconds=float(os.getenv("TASK_TIMEOUT_SECONDS", "1800")),
        telegram_bot_token=os.getenv("TELEGRAM_BOT_TOKEN", ""),
        telegram_allowed_users=tuple(
            int(uid.strip()) for uid in os.getenv("TELEGRAM_ALLOWED_USERS", "").split(",") if uid.strip()
        ),
        memory_semantic_enabled=_parse_bool("MEMORY_SEMANTIC_ENABLED", False),
        active_project=os.getenv("ACTIVE_PROJECT", "").strip(),
        learning_enabled=_parse_bool("LEARNING_ENABLED", False),
        ollama_allow_external_fallback=_parse_bool("OLLAMA_ALLOW_EXTERNAL_FALLBACK", False),
        voice_auto_listen=_parse_bool("VOICE_AUTO_LISTEN", False),
        camera_enabled=_parse_bool("CAMERA_ENABLED", False),
        camera_index=int(os.getenv("CAMERA_INDEX", "0")),
        agents_catalog_path=Path(os.getenv("AGENTS_CATALOG_PATH", "") or Path.home() / ".claude" / "agents"),
        google_credentials_path=_resolve_path(os.getenv("GOOGLE_OAUTH_CREDENTIALS_PATH", "credentials.json")),
        google_token_path=_resolve_path(os.getenv("GOOGLE_OAUTH_TOKEN_PATH", "data/google_token.json")),
        full_disk_access=_parse_bool("FULL_DISK_ACCESS", False),
        server_host=os.getenv("SERVER_HOST", "127.0.0.1").strip(),
        server_port=int(os.getenv("SERVER_PORT", "8642")),
        server_autostart=_parse_bool("SERVER_AUTOSTART", True),
        whatsapp_bridge_port=int(os.getenv("WHATSAPP_BRIDGE_PORT", "8650")),
        mcp_config_path=_resolve_path(os.getenv("MCP_CONFIG_PATH", "config/mcp_servers.json")),
    )
