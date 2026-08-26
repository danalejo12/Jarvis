"""Launcher dedicado para el bot de Telegram de JARVIS."""
from __future__ import annotations

import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

from app.core.config import load_settings
from app.core.logging_setup import get_logger, setup_logging
from app.database.db import init_db
from app.memory.vault import ObsidianVault


def main() -> None:
    settings = load_settings()
    setup_logging(settings)
    log = get_logger("telegram_launcher")

    if not settings.telegram_bot_token:
        print("Falta TELEGRAM_BOT_TOKEN en .env")
        return

    init_db(settings.database_path)
    vault = ObsidianVault(settings.obsidian_vault_path)

    from main import _build_jarvis_core
    from app.application.controller import ApplicationController
    from app.interfaces.telegram import TelegramInterface
    from app.security.confirmation import AutoDenyConfirmationProvider
    from app.voice.factory import create_stt_provider

    # AutoDenyConfirmationProvider — mismo motivo que _automation_core_factory
    # en main.py: sin esto, cualquier tool MEDIUM/HIGH pedía confirmación por
    # ConsoleConfirmationProvider (lee de stdin), que en este proceso sin
    # consola atendida se colgaba hasta el timeout de 120s y recién ahí
    # denegaba. Ahora deniega al instante, sin el cuelgue.
    core = _build_jarvis_core(settings, vault, confirmation=AutoDenyConfirmationProvider())
    controller = ApplicationController(core)

    try:
        stt = create_stt_provider(settings)
    except Exception:
        log.warning("No se pudo cargar STT — las notas de voz de Telegram no se transcribirán.", exc_info=True)
        stt = None

    if not settings.telegram_allowed_users:
        log.warning(
            "TELEGRAM_ALLOWED_USERS está vacío: CUALQUIERA que le escriba a este bot "
            "puede usarlo y ejecutar tools de riesgo SAFE (leer archivos, git, memoria, etc.)."
        )

    telegram = TelegramInterface(
        token=settings.telegram_bot_token,
        controller=controller,
        stt=stt,
        allowed_users=list(settings.telegram_allowed_users) if settings.telegram_allowed_users else None,
    )

    log.info("Bot de Telegram iniciado")
    print("Bot de Telegram activo. Ctrl+C para detener.")
    telegram.run()


if __name__ == "__main__":
    main()
