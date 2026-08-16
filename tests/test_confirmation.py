from __future__ import annotations

import pytest

from app.security import confirmation as confirmation_module
from app.security.confirmation import AutoDenyConfirmationProvider, ConsoleConfirmationProvider


@pytest.mark.parametrize("respuesta", ["s", "S", "si", "sí", "y", "yes"])
async def test_confirm_accepts_affirmative_answers(monkeypatch, respuesta):
    monkeypatch.setattr(confirmation_module, "input", lambda prompt: respuesta, raising=False)

    autorizado = await ConsoleConfirmationProvider().confirm("¿Autorizas X?")

    assert autorizado is True


@pytest.mark.parametrize("respuesta", ["n", "no", "", "cualquier cosa"])
async def test_confirm_rejects_anything_else(monkeypatch, respuesta):
    monkeypatch.setattr(confirmation_module, "input", lambda prompt: respuesta, raising=False)

    autorizado = await ConsoleConfirmationProvider().confirm("¿Autorizas X?")

    assert autorizado is False


async def test_confirm_denies_on_eof(monkeypatch):
    def _raise(prompt: str) -> str:
        raise EOFError()

    monkeypatch.setattr(confirmation_module, "input", _raise, raising=False)

    autorizado = await ConsoleConfirmationProvider().confirm("¿Autorizas X?")

    assert autorizado is False


async def test_auto_deny_confirmation_always_denies():
    # Usada por las automatizaciones (Fase 8): no hay nadie para autorizar.
    autorizado = await AutoDenyConfirmationProvider().confirm("¿Autorizas 'ejecutar_comando'?")

    assert autorizado is False
