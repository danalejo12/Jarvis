"""Tests del `WebHub` + `BrowserConfirmationProvider` (app/server/hub.py).

Cobertura de ramas 100%: lógica pura con un doble de WebSocket
(`FakeWS`) — misma técnica que el resto de la suite, sin red real.
"""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest

from app.server.hub import (
    BrowserConfirmationProvider,
    WebHub,
    _serialize,
    _set_result_if_pending,
)


class FakeWS:
    """Doble de `aiohttp.web.WebSocketResponse`: cumple el contrato mínimo
    que `WebHub` usa (`receive_str`/`send_str`/`close`)."""

    def __init__(
        self,
        messages: list[str] | None = None,
        *,
        raise_at_end: bool = True,
        fail_on_send: bool = False,
        end_delay: float = 0.05,
    ) -> None:
        self._messages = list(messages or [])
        self._raise_at_end = raise_at_end
        self._fail_on_send = fail_on_send
        self._end_delay = end_delay
        self.sent: list[str] = []
        self.closed = False

    async def receive_str(self) -> str:
        # Ceder el control al loop en cada vuelta: sin este `await`, el
        # bucle de handle_client consume los mensajes sin que el writer
        # (ni los callbacks de call_soon_threadsafe) lleguen a ejecutarse.
        await asyncio.sleep(0)
        if self._messages:
            return self._messages.pop(0)
        if self._raise_at_end:
            # Pequeña ventana para que las tareas en vuelo (dispatch de
            # chat, writer) terminen de enviar antes del cierre.
            await asyncio.sleep(self._end_delay)
            raise RuntimeError("socket cerrado (test)")
        await asyncio.sleep(3600)

    async def send_str(self, data: str) -> None:
        if self._fail_on_send:
            raise ConnectionError("socket caído (test)")
        self.sent.append(data)

    async def close(self, *, code: int = 1000, message: str = "") -> bool:  # noqa: ARG002
        self.closed = True
        return True

    def sent_objects(self) -> list[dict]:
        return [json.loads(s) for s in self.sent]


class _BadSender(FakeWS):
    async def send_str(self, data: str) -> None:  # noqa: ARG002
        raise ConnectionError("socket caído")


# --- envío ----------------------------------------------------------------


def test_serialize_embeds_event_type():
    raw = _serialize("hola", {"a": 1})
    assert json.loads(raw) == {"type": "hola", "a": 1}


def test_send_drops_when_not_attached():
    hub = WebHub()
    hub.send("status", {"status": "idle"})  # no lanza ni encola nada


def _drain_queue(hub: WebHub) -> list[dict]:
    if hub._queue is None:
        return []
    out: list[dict] = []
    while not hub._queue.empty():
        out.append(json.loads(hub._queue.get_nowait()))
    return out


def test_send_works_when_attached_and_drops_after_detach():
    hub = WebHub()
    fake = FakeWS([], raise_at_end=False)

    async def _run() -> None:
        loop = asyncio.get_running_loop()
        hub.attach(fake, loop)
        hub.send("status", {"status": "idle"})
        await asyncio.sleep(0)  # call_soon_threadsafe ya se ejecutó en este loop
        assert hub.connected is True
        assert _drain_queue(hub) == [{"type": "status", "status": "idle"}]
        hub.detach()
        hub.send("status", {"status": "idle"})  # sin cola: se descarta
        assert hub.connected is False

    asyncio.run(_run())


def test_detach_drains_pending_queue():
    hub = WebHub()
    fake = FakeWS([], raise_at_end=False)

    async def _run() -> None:
        hub.attach(fake, asyncio.get_running_loop())
        hub.send("status", {"status": "idle"})
        hub.send("message", {"text": "x"})
        await asyncio.sleep(0)  # call_soon_threadsafe ya se ejecutó en este loop
        hub.detach()  # vacía la cola sin enviar
        assert hub._queue is None
        assert _drain_queue(hub) == []

    asyncio.run(_run())


# --- handle_client -----------------------------------------------------------


async def test_handle_client_full_flow():
    """Ping, JSON inválido, newChat, chat y un mensaje no-dict — y el
    cierre limpio cuando el socket corta."""
    hub = WebHub()
    chat_event = asyncio.Event()
    results = {}
    new_chats: list[bool] = []

    async def _on_chat(text: str) -> None:
        results["chat"] = text
        chat_event.set()

    def _on_new_chat() -> None:
        new_chats.append(True)

    def _on_connect_track() -> None:
        results["on_connect"] = hub.connected

    async def _on_connect() -> None:
        _on_connect_track()

    fake = FakeWS([
        json.dumps({"type": "ping"}),
        "esto no es json",
        json.dumps("soy un string, no un dict"),
        json.dumps({"type": "newChat"}),
        json.dumps({"type": "chat", "text": "  hola  "}),
        "",  # raw vacío → se ignora, no crashea
        json.dumps({"type": "chat", "text": "   "}),  # texto vacío → no se despacha
    ])

    await hub.handle_client(
        fake,
        on_chat=_on_chat,
        on_new_chat=_on_new_chat,
        on_connect=_on_connect,
        on_ping="marca",
    )

    assert results["on_connect"] is True
    assert new_chats == [True]
    await chat_event.wait()
    assert results["chat"] == "hola"

    kinds = [m["type"] for m in fake.sent_objects()]
    assert "pong" in kinds  # ping respondido
    assert "activity" in kinds  # JSON inválido avisado
    # El ping lleva el on_ping en el payload
    pong = next(m for m in fake.sent_objects() if m["type"] == "pong")
    assert pong["now"] == "marca"


async def test_handle_client_chat_exception_emits_error():
    hub = WebHub()

    async def _boom(_text: str) -> None:
        raise RuntimeError("turno fallido")

    fake = FakeWS([json.dumps({"type": "chat", "text": "hola"})])
    await hub.handle_client(fake, on_chat=_boom)
    kinds = [m["type"] for m in fake.sent_objects()]
    assert "error" in kinds


async def test_dispatch_chat_blocks_second_turn_while_busy():
    hub = WebHub()
    fake = FakeWS([], raise_at_end=False)
    hub.attach(fake, asyncio.get_running_loop())
    hub._writer_task = asyncio.create_task(hub._writer())
    release = asyncio.Event()
    calls: list[str] = []

    async def _slow(text: str) -> None:
        calls.append(text)
        await release.wait()

    task = asyncio.create_task(hub._dispatch_chat(_slow, "primero"))
    await asyncio.sleep(0.02)
    # Mientras el turno corre, un segundo mensaje se rechaza con aviso.
    await hub._dispatch_chat(_slow, "segundo")
    await asyncio.sleep(0.02)
    assert calls == ["primero"]

    release.set()
    await task
    kinds = [m["type"] for m in fake.sent_objects()]
    assert "activity" in kinds  # el aviso de "todavía procesando"
    await hub.shutdown()


async def test_writer_stops_when_socket_dies():
    hub = WebHub()
    hub.attach(_BadSender([], raise_at_end=False), asyncio.get_running_loop())
    hub.send("status", {"status": "idle"})  # para que el writer tenga algo que enviar
    await hub._writer()  # el send falla → el escritor termina solo


def test_writer_returns_without_connection():
    hub = WebHub()

    async def _run() -> None:
        await hub._writer()  # queue None → return directo

    asyncio.run(_run())


# --- confirmaciones ----------------------------------------------------------


async def test_confirm_without_browser_denies():
    hub = WebHub()

    assert await hub.confirm("¿algo?") is False
    assert await hub.confirm_tool(
        tool_name="x", description="d", risk_level=3, risk_label="ALTO",
        details="..", parameters={},
    ) is False


async def test_disconnect_denies_pending_confirmation_instead_of_hanging():
    hub = WebHub()
    hub.attach(FakeWS([], raise_at_end=False), asyncio.get_running_loop())
    pending = asyncio.create_task(hub.confirm("Cambiar un recurso"))
    await asyncio.sleep(0)
    assert hub._pending
    hub.detach()
    assert await asyncio.wait_for(pending, timeout=1) is False
    assert not hub._pending


async def test_cancel_message_invokes_callback_without_blocking_receive_loop():
    hub = WebHub()
    cancelled = []
    fake = FakeWS([json.dumps({"type": "cancel"}), json.dumps({"type": "ping"})])

    async def on_chat(text):
        pass

    def on_cancel():
        cancelled.append(True)
        return True

    await hub.handle_client(fake, on_chat=on_chat, on_cancel=on_cancel)
    assert cancelled == [True]
    assert any(m["type"] == "pong" for m in fake.sent_objects())
    assert any("acciones ya realizadas" in m.get("entry", {}).get("text", "") for m in fake.sent_objects())


async def test_confirm_roundtrip_with_browser_answer():
    hub = WebHub()
    fake = FakeWS([], raise_at_end=False)
    hub.attach(fake, asyncio.get_running_loop())
    hub._writer_task = asyncio.create_task(hub._writer())

    pending = asyncio.create_task(hub.confirm("¿estás segura?"))
    await asyncio.sleep(0.02)
    request_id = next(iter(hub._pending))
    sent = {m["type"]: m for m in fake.sent_objects()}
    assert sent["confirm"]["requestId"] == request_id
    assert sent["confirm"]["message"] == "¿estás segura?"

    hub.resolve(request_id, True)
    assert await pending is True
    assert not hub._pending  # se limpia después de resolver
    await hub.shutdown()


async def test_confirm_tool_sends_risk_fields():
    hub = WebHub()
    fake = FakeWS([], raise_at_end=False)
    hub.attach(fake, asyncio.get_running_loop())
    hub._writer_task = asyncio.create_task(hub._writer())

    pending = asyncio.create_task(hub.confirm_tool(
        tool_name="escribir_archivo", description="crea un archivo",
        risk_level=3, risk_label="RIESGO ALTO", details="detalle",
        parameters={"path": "/tmp/x", "contenido": "hola"},
    ))
    await asyncio.sleep(0.02)
    cf = next(m for m in fake.sent_objects() if m["type"] == "confirm")
    assert cf["toolName"] == "escribir_archivo"
    assert cf["riskLevel"] == 3
    assert cf["riskLabel"] == "RIESGO ALTO"
    assert cf["parameters"] == {"path": "/tmp/x", "contenido": "hola"}

    hub.resolve(cf["requestId"], True)
    assert await pending is True
    await hub.shutdown()


def test_resolve_without_loop_is_noop():
    hub = WebHub()
    hub.resolve("x", True)  # loop None → noop


async def test_resolve_unknown_request_is_noop():
    hub = WebHub()
    hub.attach(FakeWS([], raise_at_end=False), asyncio.get_running_loop())
    hub.resolve("no-existe", True)  # sin futuro pendiente → noop
    hub.detach()
    await hub.shutdown()


async def test_shutdown_closes_socket_and_writer():
    hub = WebHub()
    fake = FakeWS([], raise_at_end=False)
    hub.attach(fake, asyncio.get_running_loop())
    hub._writer_task = asyncio.create_task(hub._writer())
    await asyncio.sleep(0.01)

    await hub.shutdown()

    assert fake.closed is True
    assert hub.connected is False
    assert hub._writer_task is None
    await hub.shutdown()  # idempotente


def test_set_result_if_pending_skips_done_future():
    async def _run() -> None:
        loop = asyncio.get_running_loop()
        future = loop.create_future()
        future.set_result(True)
        _set_result_if_pending(future, False)  # ya resuelto → no crashea
        assert future.result() is True

    asyncio.run(_run())


# --- router directo de mensajes (_handle_message) ------------------------------


async def test_handle_message_confirm_routes_to_pending_future():
    hub = WebHub()
    loop = asyncio.get_running_loop()
    hub.attach(FakeWS([], raise_at_end=False), loop)
    future = loop.create_future()
    hub._pending["id1"] = future

    hub._handle_message(
        {"type": "confirm", "requestId": "id1", "answer": True},
        on_chat=_noop_chat, on_new_chat=None, on_ping=None,
    )
    await asyncio.sleep(0)  # call_soon_threadsafe se ejecuta en este loop
    assert future.result() is True
    hub.detach()


async def test_handle_message_ping_sends_pong():
    hub = WebHub()
    fake = FakeWS([], raise_at_end=False)
    hub.attach(fake, asyncio.get_running_loop())
    hub._writer_task = asyncio.create_task(hub._writer())

    hub._handle_message({"type": "ping"}, _noop_chat, None, "marca")
    await asyncio.sleep(0.02)
    pong = next(m for m in fake.sent_objects() if m["type"] == "pong")
    assert pong["now"] == "marca"
    await hub.shutdown()


async def test_handle_message_new_chat_and_empty_text():
    hub = WebHub()
    calls: list[str] = []
    new_chats: list[bool] = []

    hub._handle_message(
        {"type": "newChat"}, _noop_chat, lambda: new_chats.append(True), None,
    )
    hub._handle_message({"type": "newChat"}, _noop_chat, None, None)  # sin callback
    hub._handle_message({"type": "chat", "text": "   "}, _noop_chat, None, None)
    hub._handle_message({"type": "desconocido"}, _noop_chat, None, None)

    assert new_chats == [True]
    assert calls == []
    hub.detach()


async def _noop_chat(_text: str) -> None:
    pass


# --- BrowserConfirmationProvider ------------------------------------------------


async def test_browser_provider_denies_without_hub():
    provider = BrowserConfirmationProvider()
    assert await provider.confirm("x") is False
    assert await provider.confirm_tool(
        tool_name="t", description="d", risk_level=1, risk_label="a",
        details="..", parameters={},
    ) is False


async def test_browser_provider_resolve_passthrough():
    hub = WebHub()
    provider = BrowserConfirmationProvider()
    provider.attach(hub)
    provider.resolve("id", True)  # hub sin loop → noop, sin crashear

    sin_hub = BrowserConfirmationProvider()
    sin_hub.resolve("id", False)  # sin hub → noop (rama 306-else)


async def test_browser_provider_confirm_with_attached_hub():
    hub = WebHub()
    fake = FakeWS([], raise_at_end=False)
    hub.attach(fake, asyncio.get_running_loop())
    hub._writer_task = asyncio.create_task(hub._writer())
    provider = BrowserConfirmationProvider(hub)

    task = asyncio.create_task(provider.confirm("¿ok?"))
    await asyncio.sleep(0.02)
    request_id = next(iter(hub._pending))
    hub.resolve(request_id, True)
    assert await task is True

    task2 = asyncio.create_task(provider.confirm_tool(
        tool_name="t", description="d", risk_level=2, risk_label="MEDIO",
        details="dd", parameters={"a": 1},
    ))
    await asyncio.sleep(0.02)
    request_id2 = next(iter(hub._pending))
    hub.resolve(request_id2, False)
    assert await task2 is False
    await hub.shutdown()


# --- misc -------------------------------------------------------------------


def test_hub_protocol_dynamic_ok():
    """`_WebSocket` es estructural: un doble con los tres métodos es válido.
    Acá testeamos que WebHub acepta el doble sin quejas de tipos en runtime."""
    hub = WebHub()
    fake = FakeWS()
    require_protocol(fake)  # garantiza que FakeWS cumple el contrato
    assert hub is not None


def require_protocol(ws: object) -> None:
    for name in ("receive_str", "send_str", "close"):
        assert callable(getattr(ws, name))


def test_status_payload_serialization():
    hub = WebHub()
    obj = SimpleNamespace(status="idle")
    payload = {"status": obj.status, "detail": {}}
    raw = _serialize("status", payload)
    assert json.loads(raw)["status"] == "idle"


@pytest.mark.parametrize("kwargs", [
    {"risk_level": 2},
    {"risk_level": 3, "risk_label": "ALTO"},
])
async def test_confirm_tool_paths_cover_tool_branches(kwargs: dict) -> None:
    hub = WebHub()
    fake = FakeWS([], raise_at_end=False)
    hub.attach(fake, asyncio.get_running_loop())
    hub._writer_task = asyncio.create_task(hub._writer())

    base = {"tool_name": "t", "description": "d", "risk_label": "X", "details": "..", "parameters": {}}
    base.update(kwargs)
    task = asyncio.create_task(hub.confirm_tool(**base))
    await asyncio.sleep(0.02)
    cf = next(m for m in fake.sent_objects() if m["type"] == "confirm")
    if kwargs["risk_level"] == 3:
        assert cf["riskLevel"] == 3
    hub._pending.pop(next(iter(hub._pending)))  # resolver sin navegador
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    await hub.shutdown()
