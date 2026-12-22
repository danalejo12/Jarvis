"""Launcher dedicado para el bot de Telegram de JARVIS."""
from __future__ import annotations

import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

from app.core.config import load_settings
from app.core.logging_setup import setup_logging


def main() -> None:
    settings = load_settings()
    setup_logging(settings)

    if not settings.telegram_bot_token:
        print("Falta TELEGRAM_BOT_TOKEN en .env")
        return

    identify_mode = "--identify" in sys.argv
    if identify_mode:
        from app.interfaces.telegram import TelegramInterface

        print("Modo identificación activo. Escribe /start a tu bot para ver tu ID.")
        TelegramInterface(settings.telegram_bot_token, controller=None, identify_only=True).run()
        return

    # El servidor ahora posee el canal Telegram: nunca construir un segundo
    # cerebro ni un segundo poller al usar este acceso directo.
    from main import main as jarvis_main
    sys.argv = [sys.argv[0], "--server"]
    jarvis_main()


if __name__ == "__main__":
    main()
