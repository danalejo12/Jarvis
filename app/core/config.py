from __future__ import annotations

import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv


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


def load_settings(env_file: Path | None = None) -> Settings:
    """Carga la configuración desde variables de entorno / .env.

    No lanza si `.env` no existe: en ese caso se usan los valores por
    defecto, igual que documenta `.env.example`.
    """
    load_dotenv(dotenv_path=env_file or PROJECT_ROOT / ".env")

    llm_provider = os.getenv("LLM_PROVIDER", "google").strip().lower()
    if llm_provider not in {"google", "groq", "openrouter", "anthropic", "nvidia", "ollama"}:
        raise ValueError("LLM_PROVIDER invalido. Usa google, groq, openrouter, anthropic, nvidia u ollama.")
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
        nvidia_api_key=os.getenv("NVIDIA_API_KEY", ""),
        nvidia_model=os.getenv("NVIDIA_MODEL", "meta/llama-3.3-70b-instruct"),
        nvidia_base_url=os.getenv("NVIDIA_BASE_URL", "https://integrate.api.nvidia.com/v1"),
        ollama_enabled=_parse_bool("OLLAMA_ENABLED", False),
        ollama_model=os.getenv("OLLAMA_MODEL", "mistral:latest"),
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
    )
