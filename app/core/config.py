from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class Settings:
    llm_provider: str
    model: str
    google_api_key: str = field(repr=False)
    groq_api_key: str = field(repr=False)
    openrouter_api_key: str = field(repr=False)
    anthropic_api_key: str = field(repr=False)

    obsidian_vault_path: Path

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

    debug: bool

    database_path: Path
    log_dir: Path
    log_level: str


def _resolve_path(raw: str) -> Path:
    path = Path(raw)
    if not path.is_absolute():
        path = PROJECT_ROOT / path
    return path


def load_settings(env_file: Path | None = None) -> Settings:
    """Carga la configuración desde variables de entorno / .env.

    No lanza si `.env` no existe: en ese caso se usan los valores por
    defecto, igual que documenta `.env.example`.
    """
    load_dotenv(dotenv_path=env_file or PROJECT_ROOT / ".env")

    return Settings(
        llm_provider=os.getenv("LLM_PROVIDER", "google"),
        model=os.getenv("MODEL", "gemini-flash-lite-latest"),
        google_api_key=os.getenv("GOOGLE_API_KEY", ""),
        groq_api_key=os.getenv("GROQ_API_KEY", ""),
        openrouter_api_key=os.getenv("OPENROUTER_API_KEY", ""),
        anthropic_api_key=os.getenv("ANTHROPIC_API_KEY", ""),
        obsidian_vault_path=_resolve_path(os.getenv("OBSIDIAN_VAULT_PATH", "./JARVIS_VAULT")),
        stt_provider=os.getenv("STT_PROVIDER", "local"),
        tts_provider=os.getenv("TTS_PROVIDER", "edge"),
        tts_voice=os.getenv("TTS_VOICE", "es-MX-JorgeNeural"),
        wake_word=os.getenv("WAKE_WORD", "jarvis"),
        push_to_talk_key=os.getenv("PUSH_TO_TALK_KEY", "f9"),
        stt_model=os.getenv("STT_MODEL", "base"),
        stt_language=os.getenv("STT_LANGUAGE", "es"),
        confirm_medium_risk=os.getenv("CONFIRM_MEDIUM_RISK", "true").strip().lower() == "true",
        enable_blocked_tools=os.getenv("ENABLE_BLOCKED_TOOLS", "false").strip().lower() == "true",
        automation_check_interval_seconds=int(os.getenv("AUTOMATION_CHECK_INTERVAL", "30")),
        debug=os.getenv("DEBUG", "false").strip().lower() == "true",
        database_path=_resolve_path(os.getenv("DATABASE_PATH", "./data/jarvis.db")),
        log_dir=_resolve_path(os.getenv("LOG_DIR", "./logs")),
        log_level=os.getenv("LOG_LEVEL", "INFO").upper(),
    )
