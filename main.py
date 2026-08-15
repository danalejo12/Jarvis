from __future__ import annotations

import sys

from app.core.config import load_settings
from app.core.logging_setup import get_logger, setup_logging
from app.database.db import init_db


def main() -> None:
    # La consola de Windows no siempre usa UTF-8 por defecto; sin esto,
    # acentos/ñ/em-dash se corrompen en cmd.exe/PowerShell.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8")

    settings = load_settings()
    setup_logging(settings)
    log = get_logger("main")

    log.info("Iniciando JARVIS — Fase 1 (Foundation)")

    init_db(settings.database_path)
    log.info("Base de datos lista en %s", settings.database_path)

    log.info("Vault de memoria configurado en %s", settings.obsidian_vault_path)
    log.info("Proveedor LLM configurado: %s (modelo: %s)", settings.llm_provider, settings.model)

    print("=" * 42)
    print(" JARVIS — Foundation")
    print("=" * 42)
    print(f" Base de datos : {settings.database_path}")
    print(f" Vault         : {settings.obsidian_vault_path}")
    print(f" Logs          : {settings.log_dir}")
    print(f" LLM provider  : {settings.llm_provider} ({settings.model})")
    print(f" Debug         : {settings.debug}")
    print("=" * 42)
    print(" Cerebro, voz y herramientas se conectan en fases futuras.")


if __name__ == "__main__":
    main()
