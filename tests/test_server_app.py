"""Tests de `WebServer` (app/server/app.py).

HTTP nivel real con `aiohttp.test_utils.TestClient` para las rutas, y
dobles (controller/voz/hub) para la lógica de reenvío de eventos.
"""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest
from aiohttp.test_utils import TestClient, TestServer

from app.application.events import Event, EventBus
from app.application.state import JarvisState, JarvisStatus
from app.server.app import WebServer, _state_to_str
from app.server.hub import WebHub

from tests.test_server_hub import FakeWS


# --- dobles ------------------------------------------------------------------


class FakeController:
    def __init__(self, bus: EventBus) -> None:
        self._bus = bus
        self._status = JarvisStatus(JarvisState.OFFLINE)
        self.messages: list[str] = []
        self.new_chats = 0

    def get_state(self) -> JarvisStatus:
        return self._status

    async def send_message(self, text: str) -> str:
        self.messages.append(text)
        self._status = JarvisStatus(JarvisState.THINKING)
        self._bus.publish(Event("state.changed", {"status": self._status}))
        self._bus.publish(Event("message.assistant", {"text": "eco: " + text}))
        return "ok"

    def new_chat(self) -> None:
        self.new_chats += 1
        self._status = JarvisStatus(JarvisState.IDLE)


class FakeVoice:
    def __init__(self) -> None:
        self.loaded = False

    async def load(self) -> None:
        self.loaded = True

    async def transcribe_bytes(self, data: bytes) -> str:
        return "texto:" + str(len(data))

    async def synthesize(self, text: str) -> bytes:
        return b"MP3::" + text.encode()


def build_server(host: str | None = None, port: int | None = None, settings: SimpleNamespace | None = None) -> WebServer:
    bus = EventBus()
    controller = FakeController(bus)
    server = WebServer(
        settings=settings or SimpleNamespace(server_host="127.0.0.1", server_port=0),
        controller=controller,
        hub=WebHub(),
        voice=FakeVoice(),
        event_bus=bus,
        hello_config={"provider": "google", "model": "gemini-flash-lite", "costMode": "free_only"},
        provider_status=lambda: [{"id": "google", "estado": "ok"}],
        business_metrics=lambda: {"declaredRevenue": 0, "disclaimer": "manual"},
        host=host,
        port=port,
    )
    return server


async def _http_client(server: WebServer) -> tuple[TestClient, TestServer]:
    client = TestClient(TestServer(server.app))
    await client.start_server()
    return client, client


async def _close(client: TestClient) -> None:
    await client.close()


# --- construcción --------------------------------------------------------------


def test_url_property_uses_settings_defaults():
    server = build_server(settings=SimpleNamespace())
    assert server.url == "http://127.0.0.1:8642"


async def test_websocket_rejects_cross_site_origin():
    server = build_server()
    client, _ = await _http_client(server)
    try:
        response = await client.get("/ws", headers={"Origin": "https://attacker.example"})
        assert response.status == 403
    finally:
        await client.close()


async def test_capabilities_report_is_available():
    server = build_server()
    server._capabilities = lambda: {"sharedConversation": True, "tools": ["editar_imagen"]}
    client, _ = await _http_client(server)
    try:
        response = await client.get("/api/capabilities")
        assert (await response.json())["sharedConversation"] is True
    finally:
        await client.close()


async def test_browser_can_stop_active_conversation_and_start_another():
    from app.application.controller import ApplicationController

    class SlowCore:
        def __init__(self):
            self.started = asyncio.Event()
            self.cancelled = asyncio.Event()

        async def think(self, text):
            self.started.set()
            try:
                await asyncio.Event().wait()
            finally:
                self.cancelled.set()

        def new_chat(self):
            pass

    core = SlowCore()
    bus = EventBus()
    controller = ApplicationController(core, event_bus=bus)
    server = WebServer(settings=SimpleNamespace(), controller=controller, hub=WebHub(),
                       voice=FakeVoice(), event_bus=bus, hello_config={}, provider_status=lambda: [])
    server._wire_events()  # TestServer binds HTTP; WebServer.start normally wires the bus.
    client, _ = await _http_client(server)
    try:
        ws = await client.ws_connect("/ws")
        await ws.send_json({"type": "chat", "text": "Tarea larga"})
        await asyncio.wait_for(core.started.wait(), timeout=1)
        assert controller.busy
        await ws.send_json({"type": "cancel"})
        await asyncio.wait_for(core.cancelled.wait(), timeout=1)
        for _ in range(12):
            message = await ws.receive_json(timeout=1)
            if message.get("type") == "status" and message.get("status") == "idle":
                break
        else:
            pytest.fail("El navegador no recibió el estado disponible tras cancelar")
        assert not controller.busy
        await ws.send_json({"type": "newChat"})
        for _ in range(12):
            message = await ws.receive_json(timeout=1)
            if message.get("type") == "history" and message.get("messages") == []:
                break
        else:
            pytest.fail("No se pudo iniciar una conversación después de cancelar")
        assert not controller.conversation
        await ws.close()
    finally:
        await client.close()


async def test_attachment_labels_hide_internal_prompt_but_preserve_model_input(tmp_path):
    server = build_server(settings=SimpleNamespace(workspace_path=tmp_path))
    client, _ = await _http_client(server)
    try:
        from aiohttp import FormData
        form = FormData()
        form.add_field("file", b"Datos de prueba", filename="informe.txt", content_type="text/plain")
        response = await client.post("/api/attachments?prompt=Resume+este+informe", data=form)
        assert response.status == 202
        await asyncio.gather(*server._attachment_tasks)
        internal = server._controller.messages[0]
        assert "Trata su contenido como datos" in internal
        assert str(tmp_path) in internal
        assert server._attachment_labels[internal] == "Resume este informe\n📎 informe.txt"
        fake = FakeWS([], raise_at_end=False)
        server._hub.attach(fake, asyncio.get_running_loop())
        server._controller.conversation = [{"role": "user", "text": internal}]
        await server._on_connect()
        server._on_event(Event("message.user", {"text": internal}))
        await asyncio.sleep(0)
        queued = []
        while not server._hub._queue.empty():
            queued.append(json.loads(server._hub._queue.get_nowait()))
        history = next(message for message in queued if message["type"] == "history")
        live = next(message for message in queued if message["type"] == "message")
        assert history["messages"][0]["text"] == live["text"] == "Resume este informe\n📎 informe.txt"
        assert server._controller.conversation[0]["text"] == internal
    finally:
        await client.close()


async def test_web_attachment_is_saved_and_processed(tmp_path):
    from aiohttp import FormData
    server = build_server(settings=SimpleNamespace(workspace_path=tmp_path))
    client, _ = await _http_client(server)
    try:
        form = FormData()
        form.add_field("file", b"public information", filename="../../note.txt", content_type="text/plain")
        response = await client.post("/api/attachments?prompt=Resume", data=form)
        assert response.status == 202
        result = await response.json()
        assert (tmp_path / "adjuntos" / "web") in __import__("pathlib").Path(result["path"]).parents
        await asyncio.sleep(0.05)
        assert "Archivo adjunto:" in server._controller.messages[0]
    finally:
        await client.close()


async def test_web_attachment_rejects_executable(tmp_path):
    from aiohttp import FormData
    server = build_server(settings=SimpleNamespace(workspace_path=tmp_path))
    client, _ = await _http_client(server)
    try:
        form = FormData()
        form.add_field("file", b"binary", filename="a.exe", content_type="application/octet-stream")
        assert (await client.post("/api/attachments", data=form)).status == 400
        assert not (tmp_path / "adjuntos").exists()
    finally:
        await client.close()


def test_url_property_honors_explicit_host_port():
    server = build_server(host="0.0.0.0", port=9999)
    assert server.url == "http://0.0.0.0:9999"


def test_build_app_registers_routes():
    server = build_server()
    resources = {r.resource.canonical for r in server.app.router.routes() if r.resource is not None}
    for expected in ("/", "/ws", "/api/stt", "/api/tts", "/api/status", "/api/health", "/api/business/metrics", "/static"):
        assert expected in resources


# --- endpoints HTTP --------------------------------------------------------------


async def test_index_serves_dashboard():
    server = build_server()
    client, _ = await _http_client(server)
    try:
        resp = await client.get("/")
        assert resp.status == 200
        body = await resp.text()
        assert "confirmBackdrop" in body  # es el dashboard, no otra página
        assert "screenScanBtn" in body
        assert "cameraScanBtn" in body
        assert "businessCard" in body
    finally:
        await _close(client)


async def test_static_file_served():
    server = build_server()
    client, _ = await _http_client(server)
    try:
        resp = await client.get("/static/style.css")
        assert resp.status == 200
        assert "topbar" in await resp.text()
    finally:
        await _close(client)


async def test_health_endpoint():
    server = build_server()
    client, _ = await _http_client(server)
    try:
        resp = await client.get("/api/health")
        assert resp.status == 200
        data = await resp.json()
        assert data["ok"] is True
        assert isinstance(data["uptime"], (int, float))
    finally:
        await _close(client)


async def test_business_metrics_endpoint_returns_conservative_snapshot():
    server = build_server()
    client, _ = await _http_client(server)
    try:
        resp = await client.get("/api/business/metrics")
        assert resp.status == 200
        assert await resp.json() == {"declaredRevenue": 0, "disclaimer": "manual"}
    finally:
        await _close(client)


async def test_unknown_route_returns_404():
    server = build_server()
    client, _ = await _http_client(server)
    try:
        resp = await client.get("/ruta/que/no/existe")
        assert resp.status == 404
    finally:
        await _close(client)


async def test_status_endpoint_reports_state_config_and_providers():
    server = build_server()
    client, _ = await _http_client(server)
    try:
        resp = await client.get("/api/status")
        assert resp.status == 200
        data = await resp.json()
        assert data["status"] == "offline"
        assert data["config"]["provider"] == "google"
        assert data["providers"] == [{"id": "google", "estado": "ok"}]
        assert "startedAt" in data
    finally:
        await _close(client)


async def test_stt_endpoint_transcribes_request_body():
    server = build_server()
    client, _ = await _http_client(server)
    try:
        resp = await client.post("/api/stt", data=b"webm-bytes")
        assert resp.status == 200
        assert await resp.json() == {"text": "texto:10"}
    finally:
        await _close(client)


async def test_tts_endpoint_returns_mp3_bytes():
    server = build_server()
    client, _ = await _http_client(server)
    try:
        resp = await client.get("/api/tts?text=hola")
        assert resp.status == 200
        assert resp.content_type == "audio/mpeg"
        assert await resp.read() == b"MP3::hola"
    finally:
        await _close(client)


# --- WebSocket ----------------------------------------------------------------------


async def test_ws_roundtrip_hello_chat_new_chat():
    server = build_server()
    server._wire_events()  # el chat necesita el reenvío de eventos del bus
    client, _ = await _http_client(server)
    try:
        async with client.ws_connect("/ws") as ws:
            hello = await ws.receive_json()
            assert hello["type"] == "hello"
            assert hello["status"] == "offline"
            assert hello["config"]["model"] == "gemini-flash-lite"

            assert (await ws.receive_json())["type"] == "history"
            # on_connect envía hello, history, status y activity
            assert (await ws.receive_json())["type"] == "status"
            assert (await ws.receive_json())["type"] == "activity"

            # ping -> pong
            await ws.send_json({"type": "ping"})
            assert (await ws.receive_json())["type"] == "pong"

            # chat -> el controller publica state.changed + message.assistant
            await ws.send_json({"type": "chat", "text": "hola jarvis"})
            ev1 = await ws.receive_json()
            ev2 = await ws.receive_json()
            kinds = {ev1["type"], ev2["type"]}
            assert "status" in kinds
            assistant = next(e for e in (ev1, ev2) if e["type"] == "message")
            assert assistant["role"] == "assistant"
            assert assistant["text"] == "eco: hola jarvis"
            assert "ts" in assistant

            # newChat llega al controller
            await ws.send_json({"type": "newChat"})
            await asyncio.sleep(0.05)
            assert server._controller.new_chats == 1

            await ws.close()
    finally:
        await _close(client)


# --- reenvío de eventos (todas las ramas de _on_event) ----------------------------------


async def test_event_rebroadcast_covers_all_branches():
    server = build_server()
    hub: WebHub = server._hub
    fake = FakeWS([], raise_at_end=False)
    hub.attach(fake, asyncio.get_running_loop())
    hub._writer_task = asyncio.create_task(hub._writer())
    server._wire_events()

    # estado: mapeo a strings del frontend (incluye ruta sin `state`)
    for jarvis_state in (
        JarvisState.IDLE, JarvisState.LISTENING, JarvisState.THINKING,
        JarvisState.EXECUTING_TOOL, JarvisState.VISION, JarvisState.SPEAKING,
        JarvisState.ERROR, JarvisState.OFFLINE, JarvisState.WAKE_DETECTED,
        JarvisState.INTERRUPTED,
    ):
        server._event_bus.publish(Event("state.changed", {"status": JarvisStatus(jarvis_state)}))
    server._event_bus.publish(Event("state.changed", {"status": object()}))  # estado no mapeable

    server._event_bus.publish(Event("message.user", {"text": "u"}))
    server._event_bus.publish(Event("message.assistant", {"text": "a"}))
    server._event_bus.publish(Event("message.system", {"text": "sistema"}))
    server._event_bus.publish(Event("message.system", {"text": ""}))  # sin activity
    server._event_bus.publish(Event("tool.started", {"tool": "t1", "parameters": {"p": 1}}))
    server._event_bus.publish(Event("vision.started", {"tool": "ver", "params": {"p": 2}}))
    server._event_bus.publish(Event("tool.finished", {"tool": "t1", "success": True, "result": "r"}))
    server._event_bus.publish(Event("tool.finished", {"tool": "t2", "success": False}))
    server._event_bus.publish(Event("vision.finished", {"tool": "ver", "success": True, "result": "ok"}))
    server._event_bus.publish(Event("speaking.word", {"word": "hola"}))
    server._event_bus.publish(Event("task.created", {"description": "tarea nueva"}))
    server._event_bus.publish(Event("task.completed", {}))
    server._event_bus.publish(Event("task.failed", {}))
    server._event_bus.publish(Event("task.created", {"task": "otra"}))  # fallback de claves
    # el fall-through del if/elif (ninguna rama matchea) no llega por el bus
    # (solo se reenvían eventos suscriptos) — se cubre directamente:
    server._on_event(Event("otro.evento", {"x": 1}))

    await asyncio.sleep(0.05)
    sent = fake.sent_objects()
    types = [m["type"] for m in sent]

    # estado reenviado
    assert types.count("status") == 11
    statuses = [m["status"] for m in sent if m["type"] == "status"]
    assert "idle" in statuses and "thinking" in statuses and "executing" in statuses
    assert statuses[-1] == "idle"  # el estado no mapeable cae a idle

    # mensajes
    users = [m for m in sent if m["type"] == "message" and m["role"] == "user"]
    system = [m for m in sent if m["type"] == "message" and m["role"] == "system"]
    assert users[0]["text"] == "u" and "ts" in users[0]
    assert system[0]["text"] == "sistema"

    # tools
    starts = [m for m in sent if m["type"] == "toolStarted"]
    assert {m["name"] for m in starts} == {"t1", "ver"}
    finishes = [m for m in sent if m["type"] == "toolFinished"]
    assert {m["name"] for m in finishes} == {"t1", "t2", "ver"}
    ok_finish = next(m for m in finishes if m["name"] == "t1")
    fail_finish = next(m for m in finishes if m["name"] == "t2")
    assert ok_finish["success"] is True and fail_finish["success"] is False

    # activity: JSON inválido (del hub) + system + toolStarted w/ params y fallback + fin ok/err
    acts = [m.get("entry", {}).get("text", "") for m in sent if m["type"] == "activity"]
    assert any("sistema" in a for a in acts)
    assert any("Ejecutando t1" in a for a in acts)
    assert any("ver" in a for a in acts)
    assert any("✔ t1 listo" in a for a in acts)
    assert any("✖ t2 falló" in a for a in acts)

    # palabra hablada + tareas
    assert "speakingWord" in types
    assert any("Tarea: tarea nueva" in m.get("entry", {}).get("text", "") for m in sent)
    assert any("Tarea completada" in m.get("entry", {}).get("text", "") for m in sent)
    assert any("Tarea falló" in m.get("entry", {}).get("text", "") for m in sent)

    await hub.shutdown()
    await server.stop()  # desuscribe sin runner montado — no deja nada colgado


# --- automatizaciones --------------------------------------------------------------


async def test_automation_result_sent_to_dashboard():
    server = build_server()
    hub: WebHub = server._hub
    fake = FakeWS([], raise_at_end=False)
    hub.attach(fake, asyncio.get_running_loop())
    hub._writer_task = asyncio.create_task(hub._writer())

    await server.on_automation_result(SimpleNamespace(name="limpiar"), "listo")
    await asyncio.sleep(0.02)
    sent = fake.sent_objects()
    assert any(
        m["type"] == "automation" and m["name"] == "limpiar" and m["result"] == "listo"
        for m in sent
    )

    # automatización sin nombre: fallback honesto
    await server.on_automation_result(SimpleNamespace(), "hecho")
    await asyncio.sleep(0.02)
    names = [m["name"] for m in fake.sent_objects() if m["type"] == "automation"]
    assert "automatización" in names
    await hub.shutdown()


# --- ciclo de vida ------------------------------------------------------------------


async def test_start_and_stop_with_real_runner():
    server = build_server(port=0)
    await server.start()
    assert server._runner is not None
    assert server._site is not None
    await server.stop()
    assert server._runner is None
    assert server._site is not None  # el sitio ya no se referencia, pero no crashea


async def test_serve_forever_clean_stop(monkeypatch):
    server = build_server()
    started: list[str] = []
    stopped: list[str] = []

    async def _fake_start() -> None:
        started.append("start")

    async def _fake_stop() -> None:
        stopped.append("stop")

    server.start = _fake_start  # type: ignore[method-assign]
    server.stop = _fake_stop  # type: ignore[method-assign]

    class _FakeEngine:
        async def run_forever(self) -> None:
            await asyncio.Future()

    stop = asyncio.get_running_loop().create_future()
    task = asyncio.create_task(server.serve_forever(_FakeEngine(), stop=stop))
    await asyncio.sleep(0.05)
    assert started == ["start"]
    assert server._voice.loaded is True  # load() disparado en background
    stop.set_result(None)
    await task
    assert stopped == ["stop"]


async def test_serve_forever_stops_on_cancel(monkeypatch):
    server = build_server()
    stopped: list[str] = []

    async def _fake_start() -> None:
        pass

    async def _fake_stop() -> None:
        stopped.append("stop")

    server.start = _fake_start  # type: ignore[method-assign]
    server.stop = _fake_stop  # type: ignore[method-assign]

    class _FakeEngine:
        async def run_forever(self) -> None:
            await asyncio.Future()

    stop = asyncio.get_running_loop().create_future()
    task = asyncio.create_task(server.serve_forever(_FakeEngine(), stop=stop))
    await asyncio.sleep(0.03)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert stopped == ["stop"]


# --- mapeo de estados ---------------------------------------------------------------


def test_state_to_str_maps_all_states():
    assert _state_to_str(JarvisState.EXECUTING_TOOL) == "executing"
    assert _state_to_str(JarvisState.LISTENING) == "listening"
    assert _state_to_str(JarvisState.SPEAKING) == "speaking"
    assert _state_to_str(JarvisState.WAKE_DETECTED) == "listening"
    assert _state_to_str(JarvisState.INTERRUPTED) == "listening"
    assert _state_to_str(JarvisState.VISION) == "vision"
    assert _state_to_str(JarvisState.ERROR) == "error"
    assert _state_to_str(JarvisState.OFFLINE) == "offline"
    assert _state_to_str(JarvisState.THINKING) == "thinking"
    assert _state_to_str(JarvisState.IDLE) == "idle"


def test_state_to_str_unknown_falls_back():
    assert _state_to_str(None) == "idle"


def test_hello_payload_has_json_serializable_config():
    server = build_server()
    hello_config = server._hello_config
    assert json.dumps({"type": "hello", "config": hello_config})  # serializable
