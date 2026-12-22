from __future__ import annotations

import logging
import os

import pytest


@pytest.fixture(autouse=True)
def _restore_environment():
    """load_settings() vuelca .env en el proceso; sin esto, el resultado de
    un test dependía de cuáles se hubieran ejecutado antes."""
    original = dict(os.environ)
    yield
    os.environ.clear()
    os.environ.update(original)


@pytest.fixture(autouse=True)
def _isolated_model_health(tmp_path, monkeypatch):
    """Ningún test debe depender del estado real de Ollama en este equipo."""
    monkeypatch.setattr("app.core.local_model_health.HEALTH_PATH", tmp_path / "ollama-health.json")


@pytest.fixture(autouse=True)
def _reset_jarvis_logger():
    """El logger 'jarvis' es un singleton global; sin este reset, los
    handlers de un test (con su propio tmp_path) contaminarían el resto."""
    logger = logging.getLogger("jarvis")
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        handler.close()
    yield
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        handler.close()
