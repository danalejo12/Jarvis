"""Tests de las tools de WhatsApp real (Etapa 3 — Second Brain 5.0).

Service falso inyectado — nunca se arranca node. Cobertura 100% de líneas y
ramas en `app/whatsapp/tools.py`.
"""
from __future__ import annotations

import pytest

from app.whatsapp.client import WhatsAppBridgeError
from app.whatsapp.service import BridgeStartResult
from app.whatsapp.tools import (
    WhatsAppMessagesTool,
    WhatsAppQrTool,
    WhatsAppSendMessageTool,
    WhatsAppStatusTool,
    build_whatsapp_tools,
)


class _FakeService:
    def __init__(
        self,
        *,
        available=True,
        start_result=None,
        status=None,
        qr=None,
        send=None,
        messages=None,
        send_raises=None,
        messages_raises=None,
    ) -> None:
        self._available = available
        self._start = start_result or BridgeStartResult(success=True, running=True, message="ok")
        self._status = status or {"stage": "connected", "phone": "54911"}
        self._qr = qr or {"stage": "waiting_for_scan", "qr": "ABC123"}
        self._send = send or {"id": "W1"}
        self._messages = messages or {"messages": []}
        self._send_raises = send_raises
        self._messages_raises = messages_raises
        self.starts = 0

    def bridge_available(self) -> bool:
        return self._available

    async def ensure_running(self) -> BridgeStartResult:
        self.starts += 1
        return self._start

    async def status(self):
        return self._status

    async def qr(self):
        return self._qr

    async def send(self, to, text):
        if self._send_raises is not None:
            raise self._send_raises
        return self._send

    async def messages(self):
        if self._messages_raises is not None:
            raise self._messages_raises
        return self._messages


def _fail_start(message="WHATSAPP_BRIDGE_START_FAILED: crash"):
    return BridgeStartResult(success=False, running=False, message=message)


# --- build_whatsapp_tools --------------------------------------------------------


def test_build_whatsapp_tools_registers_the_available_tools():
    tools = build_whatsapp_tools(_FakeService())

    names = {t.name for t in tools}
    assert names == {
        "estado_whatsapp",
        "vincular_whatsapp",
        "enviar_mensaje_whatsapp",
        "consultar_mensajes_whatsapp",
        "gestionar_mensaje_whatsapp",
        "enviar_archivo_whatsapp",
    }


# --- estado_whatsapp ----------------------------------------------------------------


async def test_status_reports_not_available():
    tool = WhatsAppStatusTool(_FakeService(available=False))

    result = await tool.execute()

    assert result.success is False
    assert "NOT_AVAILABLE" in result.error


async def test_status_reports_start_failure():
    tool = WhatsAppStatusTool(_FakeService(start_result=_fail_start()))

    result = await tool.execute()

    assert result.success is False
    assert "crash" in result.error


async def test_status_connected_with_phone():
    tool = WhatsAppStatusTool(_FakeService(status={"stage": "connected", "phone": "54911"}))

    result = await tool.execute()

    assert result.success is True
    assert "conectado" in result.output
    assert "54911" in result.output


async def test_status_connected_without_phone():
    tool = WhatsAppStatusTool(_FakeService(status={"stage": "connected", "phone": None}))

    result = await tool.execute()

    assert result.success is True
    assert "sin número visible" in result.output


async def test_status_waiting_for_scan():
    tool = WhatsAppStatusTool(_FakeService(status={"stage": "waiting_for_scan"}))

    result = await tool.execute()

    assert result.success is True
    assert "escanealo" in result.output


async def test_status_other_stage_reports_honestly():
    tool = WhatsAppStatusTool(_FakeService(status={"stage": "reconnecting"}))

    result = await tool.execute()

    assert result.success is True
    assert "reconnecting" in result.output


def test_qr_confirmation_details():
    tool = WhatsAppQrTool(_FakeService())

    details = tool.confirmation_details({})

    assert "vincular" in details


# --- vincular_whatsapp ----------------------------------------------------------------


async def test_qr_reports_start_failure():
    tool = WhatsAppQrTool(_FakeService(start_result=_fail_start()))

    result = await tool.execute()

    assert result.success is False
    assert "crash" in result.error


async def test_qr_already_connected_with_phone():
    service = _FakeService(
        qr={"stage": "connected", "qr": None}, status={"stage": "connected", "phone": "54911"}
    )

    result = await WhatsAppQrTool(service).execute()

    assert result.success is True
    assert "ya está vinculado" in result.output
    assert "54911" in result.output


async def test_qr_connected_without_phone():
    service = _FakeService(qr={"stage": "connected", "qr": None}, status={"stage": "connected", "phone": None})

    result = await WhatsAppQrTool(service).execute()

    assert result.success is True
    assert "ya está vinculado" in result.output


async def test_qr_still_generating_no_qr_yet():
    service = _FakeService(qr={"stage": "starting", "qr": None})

    result = await WhatsAppQrTool(service).execute()

    assert result.success is False
    assert "todavía no generó" in result.error


async def test_qr_ready_for_scan(tmp_path):
    service = _FakeService(qr={"stage": "waiting_for_scan", "qr": "ME ES UN QR"})

    result = await WhatsAppQrTool(service, workspace=tmp_path).execute()

    assert result.success is True
    assert "Escaneá este QR" in result.output
    assert "ME ES UN QR" not in result.output
    assert "qrserver" not in result.output
    assert "Imagen local:" in result.output
    assert len(list((tmp_path / "imagenes").glob("whatsapp-qr-*.png"))) == 1


def test_send_confirmation_details():
    tool = WhatsAppSendMessageTool(_FakeService())

    details = tool.confirmation_details({"destinatario": "54911", "texto": "hola"})

    assert "54911" in details
    assert "hola" in details
    assert "REAL" in details


# --- enviar_mensaje_whatsapp ------------------------------------------------------------


async def test_send_missing_fields():
    tool = WhatsAppSendMessageTool(_FakeService())

    result = await tool.execute(texto="sin destinatario")

    assert result.success is False
    assert "destinatario" in result.error


async def test_send_empty_text():
    tool = WhatsAppSendMessageTool(_FakeService())

    result = await tool.execute(destinatario="54911", texto="   ")

    assert result.success is False
    assert "texto" in result.error


async def test_send_start_failure():
    tool = WhatsAppSendMessageTool(_FakeService(start_result=_fail_start("no hay bridge")))

    result = await tool.execute(destinatario="54911", texto="hola")

    assert result.success is False
    assert "no hay bridge" in result.error


async def test_send_bridge_error_surfaces():
    service = _FakeService(send_raises=WhatsAppBridgeError("whatsapp no conectado"))

    result = await WhatsAppSendMessageTool(service).execute(destinatario="54911", texto="hola")

    assert result.success is False
    assert "whatsapp no conectado" in result.error


async def test_send_success():
    service = _FakeService(send={"id": "W-42"})

    result = await WhatsAppSendMessageTool(service).execute(destinatario="54911", texto="hola jarvis")

    assert result.success is True
    assert "54911" in result.output
    assert "W-42" in result.output


# --- consultar_mensajes_whatsapp ----------------------------------------------------------


async def test_messages_start_failure():
    tool = WhatsAppMessagesTool(_FakeService(start_result=_fail_start("falló")))

    result = await tool.execute()

    assert result.success is False
    assert "falló" in result.error


async def test_messages_bridge_error_surfaces():
    service = _FakeService(messages_raises=WhatsAppBridgeError("bridge caído"))

    result = await WhatsAppMessagesTool(service).execute()

    assert result.success is False
    assert "bridge caído" in result.error


async def test_messages_empty():
    result = await WhatsAppMessagesTool(_FakeService()).execute()

    assert result.success is True
    assert "Sin mensajes" in result.output


async def test_messages_render_received_and_sent():
    service = _FakeService(
        messages={
            "messages": [
                {"fromMe": False, "from": "54911@s.whatsapp.net", "text": "hola"},
                {"fromMe": True, "from": "JARVIS", "text": "eco"},
            ]
        }
    )

    result = await WhatsAppMessagesTool(service).execute(limite=10)

    assert result.success is True
    assert "← 54911@s.whatsapp.net: hola" in result.output
    assert "→ JARVIS: eco" in result.output


async def test_messages_respects_limit():
    service = _FakeService(
        messages={
            "messages": [
                {"fromMe": False, "from": "A", "text": "1"},
                {"fromMe": False, "from": "B", "text": "2"},
            ]
        }
    )

    result = await WhatsAppMessagesTool(service).execute(limite=1)

    assert result.success is True
    assert "A: 1" not in result.output
    assert "B: 2" in result.output
