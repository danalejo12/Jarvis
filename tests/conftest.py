from __future__ import annotations

import logging

import pytest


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
