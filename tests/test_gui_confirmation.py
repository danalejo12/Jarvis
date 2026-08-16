from __future__ import annotations

import asyncio
from typing import Any

import pytest

from app.ui.gui_confirmation import GuiConfirmationProvider


class _FakeWindow:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def evaluate_js(self, script: str) -> Any:
        self.calls.append(script)


async def test_confirm_raises_when_not_attached():
    provider = GuiConfirmationProvider()

    with pytest.raises(RuntimeError):
        await provider.confirm("¿Autorizas?")


async def test_confirm_shows_modal_and_waits_for_resolve():
    provider = GuiConfirmationProvider()
    window = _FakeWindow()
    provider.attach(window, asyncio.get_running_loop())

    task = asyncio.ensure_future(provider.confirm("¿Autorizas 'escribir_archivo'?"))
    await asyncio.sleep(0)  # deja correr confirm() hasta el await del future

    assert len(window.calls) == 1
    assert "showConfirm" in window.calls[0]
    assert "escribir_archivo" in window.calls[0]
    assert not task.done()

    # Extrae el request_id que se le pasó a showConfirm para responder con él.
    request_id = window.calls[0].split("(")[1].split(",")[0].strip('"')
    provider.resolve(request_id, True)

    result = await task
    assert result is True


async def test_resolve_with_unknown_request_id_is_a_noop():
    provider = GuiConfirmationProvider()
    provider.attach(_FakeWindow(), asyncio.get_running_loop())

    provider.resolve("no-existe", True)  # no debe lanzar


async def test_confirm_can_be_denied():
    provider = GuiConfirmationProvider()
    window = _FakeWindow()
    provider.attach(window, asyncio.get_running_loop())

    task = asyncio.ensure_future(provider.confirm("¿Autorizas?"))
    await asyncio.sleep(0)
    request_id = window.calls[0].split("(")[1].split(",")[0].strip('"')
    provider.resolve(request_id, False)

    assert await task is False


# --- confirm_tool: variante estructurada (Fase 12 Definitiva) ---------------


async def test_confirm_tool_raises_when_not_attached():
    provider = GuiConfirmationProvider()

    with pytest.raises(RuntimeError):
        await provider.confirm_tool(
            tool_name="escribir_archivo", description="d", risk_level=2,
            risk_label="riesgo medio", details="detalle", parameters={"ruta": "x.txt"},
        )


async def test_confirm_tool_dispatches_structured_payload_and_waits_for_resolve():
    provider = GuiConfirmationProvider()
    window = _FakeWindow()
    provider.attach(window, asyncio.get_running_loop())

    task = asyncio.ensure_future(
        provider.confirm_tool(
            tool_name="escribir_archivo", description="Escribe un archivo",
            risk_level=2, risk_label="riesgo medio", details="Va a sobrescribir x.txt",
            parameters={"ruta": "x.txt"},
        )
    )
    await asyncio.sleep(0)

    assert len(window.calls) == 1
    script = window.calls[0]
    assert "showConfirmStructured" in script
    assert "escribir_archivo" in script
    assert "riesgo medio" in script
    assert "x.txt" in script
    assert not task.done()

    import json

    payload_json = script.split("dispatch('showConfirmStructured', ", 1)[1].rsplit(")", 1)[0]
    request_id = json.loads(payload_json)["requestId"]
    provider.resolve(request_id, True)

    assert await task is True


async def test_confirm_tool_can_be_denied():
    provider = GuiConfirmationProvider()
    window = _FakeWindow()
    provider.attach(window, asyncio.get_running_loop())

    task = asyncio.ensure_future(
        provider.confirm_tool(
            tool_name="x", description="d", risk_level=2, risk_label="riesgo medio",
            details="detalle", parameters={},
        )
    )
    await asyncio.sleep(0)

    import json

    payload_json = window.calls[0].split("dispatch('showConfirmStructured', ", 1)[1].rsplit(")", 1)[0]
    request_id = json.loads(payload_json)["requestId"]
    provider.resolve(request_id, False)

    assert await task is False
