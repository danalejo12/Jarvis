from __future__ import annotations

from app.core.config import load_settings
from app.core.logging_setup import get_logger, setup_logging

_ENV_VARS = ["LOG_DIR", "DATABASE_PATH", "OBSIDIAN_VAULT_PATH", "DEBUG", "JARVIS_TIMEZONE"]


def test_setup_logging_creates_log_file(tmp_path, monkeypatch):
    for var in _ENV_VARS:
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("LOG_DIR", str(tmp_path / "logs"))

    settings = load_settings(env_file=tmp_path / "does_not_exist.env")
    setup_logging(settings)
    log = get_logger("test")
    log.info("mensaje de prueba")

    for handler in log.parent.handlers if log.parent else []:
        handler.flush()

    log_file = settings.log_dir / "jarvis.log"
    assert log_file.exists()
    assert "mensaje de prueba" in log_file.read_text(encoding="utf-8")


def test_setup_logging_is_idempotent(tmp_path, monkeypatch):
    for var in _ENV_VARS:
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("LOG_DIR", str(tmp_path / "logs"))

    settings = load_settings(env_file=tmp_path / "does_not_exist.env")

    logger1 = setup_logging(settings)
    logger2 = setup_logging(settings)

    assert logger1 is logger2
    assert len(logger1.handlers) == 2
