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
    llm_api_key: str = field(repr=False)

    obsidian_vault_path: Path

    stt_provider: str
    tts_provider: str
    wake_word: str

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
        llm_provider=os.getenv("LLM_PROVIDER", "anthropic"),
        model=os.getenv("MODEL", "claude-sonnet-5"),
        llm_api_key=os.getenv("LLM_API_KEY", ""),
        obsidian_vault_path=_resolve_path(os.getenv("OBSIDIAN_VAULT_PATH", "./JARVIS_VAULT")),
        stt_provider=os.getenv("STT_PROVIDER", "local"),
        tts_provider=os.getenv("TTS_PROVIDER", "local"),
        wake_word=os.getenv("WAKE_WORD", "jarvis"),
        debug=os.getenv("DEBUG", "false").strip().lower() == "true",
        database_path=_resolve_path(os.getenv("DATABASE_PATH", "./data/jarvis.db")),
        log_dir=_resolve_path(os.getenv("LOG_DIR", "./logs")),
        log_level=os.getenv("LOG_LEVEL", "INFO").upper(),
    )
