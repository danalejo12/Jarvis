"""Servidor web aiohttp de JARVIS (Etapa 2 — Second Brain 5.0).

`WebServer` arma la aplicación aiohttp y la expone en
`http://<host>:<port>/`: el dashboard (`/`, `/static/*`), el WebSocket
(`/ws`) y los endpoints HTTP de voz (`/api/stt`, `/api/tts`) y de estado
(`/api/status`, `/api/health`).

El servidor NO duplica lógica de negocio: usa el mismo `ApplicationController`
que la GUI de escritorio, y publica a los mismos eventos del `EventBus` —
este archivo solo traduce esos eventos al protocolo JSON del navegador
(ver `WebServer._wire_events`).

Integration test friendly:
- `WebServer.build_app()` devuelve el `web.Application` para tests aiohttp.
- Los handlers `_ws`/`_stt`/`_tts`/`_status`/`_health` son métodos públicos,
  invocables directamente con doubles en tests unitarios.
"""

from __future__ import annotations

import asyncio
import contextlib
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from aiohttp import web

from app.application.controller import ApplicationController
from app.application.events import Event, EventBus
from app.application.state import JarvisState
from app.core.local_model_health import read_health
from app.core.logging_setup import get_logger
from app.server.hub import WebHub
from app.server.voice import WebVoice

log = get_logger("jarvis.server")

STATIC_DIR = Path(__file__).resolve().parent / "static"

# Traduce JarvisState al vocabulario del frontend — mismo mapa que la GUI
# de escritorio (`app/ui/window.py::_STATE_MAP`), para que ambos frontends
# hablen el mismo idioma con el mismo cerebro.
_STATE_MAP = {
    JarvisState.IDLE: "idle",
    JarvisState.LISTENING: "listening",
    JarvisState.THINKING: "thinking",
    JarvisState.EXECUTING_TOOL: "executing",
    JarvisState.VISION: "vision",
    JarvisState.SPEAKING: "speaking",
    JarvisState.ERROR: "error",
    JarvisState.OFFLINE: "offline",
    JarvisState.WAKE_DETECTED: "listening",
    JarvisState.INTERRUPTED: "listening",
}

#: Eventos del EventBus que el dashboard observa (mismo criterio que la GUI:
#: se suscriben uno por uno, no un wildcard, para no capturar ruido ajeno).
_BUS_EVENTS = (
    "state.changed",
    "message.user",
    "message.assistant",
    "message.system",
    "tool.started",
    "tool.finished",
    "vision.started",
    "vision.finished",
    "speaking.word",
    "task.created",
    "task.completed",
    "task.failed",
)


def _iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _state_to_str(state: JarvisState) -> str:
    return _STATE_MAP.get(state, "idle")


class WebServer:
    """Kanala único del navegador hacia el cerebro de JARVIS."""

    def __init__(
        self,
        *,
        settings: Any,
        controller: ApplicationController,
        hub: WebHub,
        voice: WebVoice,
        event_bus: EventBus,
        hello_config: dict[str, Any],
        provider_status: Callable[[], list[dict[str, Any]]],
        host: str | None = None,
        port: int | None = None,
    ) -> None:
        self._settings = settings
        self._controller = controller
        self._hub = hub
        self._voice = voice
        self._event_bus = event_bus
        self._hello_config = dict(hello_config)
        self._provider_status = provider_status
        self._host = host or getattr(settings, "server_host", "127.0.0.1")
        self._port = port or getattr(settings, "server_port", 8642)
        self._runner: web.AppRunner | None = None
        self._site: web.TCPSite | None = None
        self._started_at = _iso()
        self._app = self.build_app()

    # --- aplicación aiohttp ------------------------------------------------

    def build_app(self) -> web.Application:
        app = web.Application()
        app.router.add_get("/", self._index)
        app.router.add_get("/ws", self._ws)
        app.router.add_post("/api/stt", self._stt)
        app.router.add_get("/api/tts", self._tts)
        app.router.add_get("/api/status", self._status)
        app.router.add_get("/api/health", self._health)
        app.router.add_static("/static/", STATIC_DIR)
        return app

    @property
    def app(self) -> web.Application:
        return self._app

    @property
    def url(self) -> str:
        return f"http://{self._host}:{self._port}"

    # --- ciclo de vida ------------------------------------------------------

    async def start(self) -> None:
        self._runner = web.AppRunner(self._app, access_log=None)
        await self._runner.setup()
        self._site = web.TCPSite(self._runner, self._host, self._port)
        await self._site.start()
        self._wire_events()
        log.info("Dashboard web listo en %s/ws", self.url)

    async def stop(self) -> None:
        await self._hub.shutdown()
        for event_type in _BUS_EVENTS:
            with contextlib.suppress(ValueError):
                self._event_bus.unsubscribe(event_type, self._on_event)
        if self._runner is not None:
            await self._runner.cleanup()
        self._runner = None

    async def on_automation_result(self, automation: Any, resultado: str) -> None:
        """Conectado como `AutomationEngine.on_result`: reenvía el resultado
        de una automatización al dashboard. Async porque `on_result` es un
        callable awaitable para el engine."""
        self._hub.send("automation", {"name": getattr(automation, "name", "automatización"), "result": resultado})

    # --- wiring del EventBus -------------------------------------------------

    def _wire_events(self) -> None:
        for event_type in _BUS_EVENTS:
            self._event_bus.subscribe(event_type, self._on_event)

    def _on_event(self, event: Event) -> None:
        kind = event.type
        payload = event.payload or {}
        if kind == "state.changed":
            status = payload.get("status")
            state = getattr(status, "state", None)
            self._hub.send("status", {"status": _state_to_str(state), "detail": getattr(status, "metadata", {})})
        elif kind == "message.user":
            self._hub.send("message", {"role": "user", "text": payload.get("text", ""), "ts": _iso()})
        elif kind == "message.assistant":
            self._hub.send("message", {"role": "assistant", "text": payload.get("text", ""), "ts": _iso()})
        elif kind == "message.system":
            text = payload.get("text", "")
            self._hub.send("message", {"role": "system", "text": text, "ts": _iso()})
            if text:
                self._hub.send("activity", {"entry": {"text": text, "level": "info"}})
        elif kind in {"tool.started", "vision.started"}:
            self._hub.send("toolStarted", {
                "name": payload.get("tool", ""),
                "parameters": payload.get("parameters", payload.get("params", {})),
            })
            self._hub.send("activity", {"entry": {
                "text": f"🧰 Ejecutando {payload.get('tool', '')}...",
                "level": "warn",
            }})
        elif kind in {"tool.finished", "vision.finished"}:
            success = bool(payload.get("success"))
            self._hub.send("toolFinished", {
                "name": payload.get("tool", ""),
                "success": success,
                "result": payload.get("result", ""),
            })
            self._hub.send("activity", {"entry": {
                "text": f"{'✔' if success else '✖'} {payload.get('tool', '')} {'listo' if success else 'falló'}",
                "level": "ok" if success else "error",
            }})
        elif kind == "speaking.word":
            self._hub.send("speakingWord", {"word": payload.get("word", "")})
        elif kind == "task.created":
            self._hub.send("activity", {"entry": {
                "text": "🤖 Tarea: " + str(payload.get("description", payload.get("task", ""))),
                "level": "info",
            }})
        elif kind in {"task.completed", "task.failed"}:
            self._hub.send("activity", {"entry": {
                "text": "🤖 " + ("Tarea completada" if kind == "task.completed" else "Tarea falló"),
                "level": "ok" if kind == "task.completed" else "error",
            }})

    # --- handlers HTTP/WS -----------------------------------------------------

    async def _index(self, request: web.Request) -> web.FileResponse:
        del request
        return web.FileResponse(STATIC_DIR / "index.html")

    async def _ws(self, request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse(heartbeat=30, autoping=True)
        await ws.prepare(request)
        start = time.monotonic()
        try:
            await self._hub.handle_client(
                ws,
                on_chat=self._on_chat,
                on_new_chat=self._on_new_chat,
                on_connect=self._on_connect,
                on_ping=self._started_at,
            )
        finally:
            log.warning(
                "WS cerrado tras %.0fs: close_code=%s closed=%s",
                time.monotonic() - start,
                ws.close_code,
                ws.closed,
            )
        return ws

    async def _on_connect(self) -> None:
        self._hub.send("hello", {
            "status": _state_to_str(self._controller.get_state().state),
            "config": self._hello_config,
        })
        self._hub.send("status", {
            "status": _state_to_str(self._controller.get_state().state),
            "detail": {},
        })
        self._hub.send("activity", {"entry": {
            "text": "Navegador conectado al cerebro de JARVIS.",
            "level": "ok",
        }})

    async def _on_chat(self, text: str) -> None:
        await self._controller.send_message(text)

    def _on_new_chat(self) -> None:
        self._controller.new_chat()

    async def _stt(self, request: web.Request) -> web.Response:
        data = await request.read()
        text = await self._voice.transcribe_bytes(data)
        return web.json_response({"text": text})

    async def _tts(self, request: web.Request) -> web.Response:
        text = request.query.get("text", "")
        mp3 = await self._voice.synthesize(text)
        return web.Response(body=mp3, content_type="audio/mpeg")

    async def _status(self, request: web.Request) -> web.Response:
        del request
        return web.json_response({
            "status": _state_to_str(self._controller.get_state().state),
            "config": self._hello_config,
            "providers": self._provider_status(),
            "startedAt": self._started_at,
        })

    async def _health(self, request: web.Request) -> web.Response:
        del request
        # `ok` es la salud de este proceso: el supervisor reinicia Telegram si
        # falla. El modelo va aparte para no reiniciarlo por culpa de Ollama.
        body: dict[str, Any] = {"ok": True, "uptime": round(time.monotonic(), 1)}
        if self._hello_config.get("provider") == "ollama":
            body["model"] = await asyncio.to_thread(read_health)
        return web.json_response(body)

    # --- helper de arranque --------------------------------------------------

    async def serve_forever(self, engine: Any, *, stop: asyncio.Future[None]) -> None:
        """Corre el servidor + el motor de automatizaciones hasta que
        `stop` se resuelva (o se cancele el task)."""
        engine_task = asyncio.create_task(engine.run_forever())
        voice_task = asyncio.create_task(self._voice.load())
        await self.start()
        try:
            await stop
        finally:
            engine_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await engine_task
            voice_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await voice_task
            await self.stop()