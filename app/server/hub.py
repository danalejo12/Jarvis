"""Central de conexiones del navegador (Etapa 2 — Servidor Web).

`WebHub` administra la conexión WebSocket activa hacia el dashboard:
reenvía los eventos del cerebro (estado, mensajes, tools, confirmaciones,
automatizaciones) hacia el navegador, y enruta los mensajes que llegan del
navegador (chat, respuesta a una confirmación, nuevo chat) hacia el
`ApplicationController`.

Una sola conexión activa a la vez (el dashboard de un solo usuario): el
`WebHub` no es un servidor de chat multi-cliente, es el canal de un usuario
real hacia su JARVIS. Las confirmaciones usan el mismo patrón que
`GuiConfirmationProvider` (Fase 7): un `Future` por request, resuelto con
`call_soon_threadsafe` cuando la respuesta llega por WebSocket — nunca
bloquea el loop mientras espera.

Un matiz de diseño importante: el loop de recepción NUNCA espera a que
termine un turno de chat. Si lo hiciera, una tool MEDIUM+ que pidiera
confirmación mientras el servidor está bloqueado leyendo el siguiente
mensaje del WebSocket jamás recibiría la respuesta del navegador →
deadlock. Por eso `chat` se despacha como tarea de fondo (`create_task`) y
el loop sigue disponible para procesar `confirm`.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import uuid
from typing import Any, Awaitable, Callable, Protocol

from app.core.logging_setup import get_logger

log = get_logger("jarvis.server.hub")

#: Un cliente WebSocket mínimo: lo que `handle_client` necesita de verdad.
#: `aiohttp.web.WebSocketResponse` cumple el contrato; los tests usan un
#: doble con los mismos tres métodos.
class _WebSocket(Protocol):
    async def receive_str(self) -> str: ...
    async def send_str(self, data: str) -> None: ...
    async def close(self, *, code: int = 1000, message: str = "") -> bool: ...


def _serialize(event: str, payload: dict[str, Any]) -> str:
    return json.dumps({"type": event, **payload}, ensure_ascii=False)


class WebHub:
    """Canal de un navegador hacia el cerebro de JARVIS.

    Métodos de envío (`send`) seguros desde cualquier hilo: encolan en un
    `asyncio.Queue` y un task escritor dedicado los drena hacia el
    WebSocket — los eventos llegan del `EventBus` (síncrono) o de hilos del
    sistema, nunca directamente desde el hilo del socket.
    """

    def __init__(self) -> None:
        self._ws: _WebSocket | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._queue: asyncio.Queue[str] | None = None
        self._writer_task: asyncio.Task[None] | None = None
        self._pending: dict[str, asyncio.Future[bool]] = {}
        self._busy = False

    @property
    def connected(self) -> bool:
        return self._ws is not None

    def attach(self, ws: _WebSocket, loop: asyncio.AbstractEventLoop) -> None:
        self._ws = ws
        self._loop = loop
        self._queue = asyncio.Queue()

    def detach(self, ws: _WebSocket | None = None) -> None:
        if ws is not None and self._ws is not ws:
            return
        # A disconnected browser cannot approve a pending action. Resolve
        # denial rather than leaving the turn stuck behind an invisible modal.
        if self._loop is not None:
            for future in tuple(self._pending.values()):
                self._loop.call_soon_threadsafe(_set_result_if_pending, future, False)
        if self._queue is not None:
            # Vaciar mensajes pendientes: nadie los va a leer, y encolar más
            # en un hub desconectado sería una pérdida silenciosa de memoria.
            with contextlib.suppress(asyncio.QueueEmpty):
                while True:
                    self._queue.get_nowait()
        self._queue = None
        self._ws = None
        self._loop = None

    # --- envío ------------------------------------------------------------

    def send(self, event: str, payload: dict[str, Any] | None = None) -> None:
        """Encuela `{type: event, **payload}` hacia el navegador. Síncrono y
        seguro desde cualquier hilo (los callbacks del `EventBus` son
        síncronos; algunas señales llegan desde hilos ajenos al loop)."""
        if self._queue is None or self._loop is None:
            return  # sin navegador conectado: no hay nadie a quien avisar
        self._loop.call_soon_threadsafe(self._queue.put_nowait, _serialize(event, payload or {}))

    async def shutdown(self) -> None:
        """Cierra el socket (si hay) y espera a que el escritor termine."""
        if self._ws is not None:
            with contextlib.suppress(Exception):
                await self._ws.close()
        if self._writer_task is not None:
            self._writer_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._writer_task
        self._writer_task = None
        self.detach()

    # --- bucle de recepción ------------------------------------------------

    async def handle_client(
        self,
        ws: _WebSocket,
        *,
        on_chat: Callable[[str], Awaitable[None]],
        on_new_chat: Callable[[], None] | None = None,
        on_connect: Callable[[], Awaitable[None]] | None = None,
        on_ping: str | None = None,
        on_cancel: Callable[[], bool] | None = None,
    ) -> None:
        """Atiende una conexión de principio a fin. `on_chat` recibe el
        texto del usuario y es quien dispara `controller.send_message`;
        `on_connect` (si se pasa) se invoca apenas se conecta el navegador,
        ideal para mandar el `hello`/estado inicial.
        """
        self.attach(ws, asyncio.get_running_loop())
        writer_task = asyncio.create_task(self._writer())
        self._writer_task = writer_task
        try:
            if on_connect is not None:
                await on_connect()
            while True:
                try:
                    raw = await ws.receive_str()
                except Exception:
                    break  # el navegador cerró o el socket falló
                if not raw.strip():
                    continue
                try:
                    message = json.loads(raw)
                except json.JSONDecodeError:
                    self.send("activity", {
                        "entry": {"text": "Mensaje del navegador inválido (JSON mal formado).", "level": "error"}
                    })
                    continue
                if not isinstance(message, dict):
                    continue
                self._handle_message(message, on_chat, on_new_chat, on_ping, on_cancel)
        finally:
            writer_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await writer_task
            if self._writer_task is writer_task:
                self._writer_task = None
            self.detach(ws)

    def _handle_message(
        self,
        message: dict[str, Any],
        on_chat: Callable[[str], Awaitable[None]],
        on_new_chat: Callable[[], None] | None,
        on_ping: str | None,
        on_cancel: Callable[[], bool] | None = None,
    ) -> None:
        mtype = message.get("type")
        if mtype == "chat":
            text = str(message.get("text", "")).strip()
            if text:
                # Tarea de fondo a propósito: la confirmación de una tool
                # (MEDIUM/HIGH) tiene que poder llegar mientras el turno
                # corre — ver el docstring del módulo.
                asyncio.create_task(self._dispatch_chat(on_chat, text))
        elif mtype == "confirm":
            self.resolve(
                str(message.get("requestId", "")),
                message.get("answer") is True,
            )
        elif mtype == "newChat":
            if on_new_chat is not None:
                try:
                    on_new_chat()
                except RuntimeError as exc:
                    self.send("error", {"message": str(exc)})
        elif mtype == "ping":
            self.send("pong", {"now": on_ping or ""})
        elif mtype == "cancel":
            cancelled = on_cancel is not None and on_cancel()
            self.send("activity", {"entry": {
                "text": "Se solicitó detener la tarea. Las acciones ya realizadas se conservan."
                if cancelled else "No hay una tarea activa para detener.",
                "level": "info",
            }})

    async def _dispatch_chat(self, on_chat: Callable[[str], Awaitable[None]], text: str) -> None:
        if self._busy:
            self.send("activity", {
                "entry": {"text": "JARVIS todavía está procesando el mensaje anterior — esperá un instante.", "level": "info"}
            })
            return
        self._busy = True
        try:
            await on_chat(text)
        except Exception:  # noqa: BLE001 — un turno fallido no debe matar el loop
            log.exception("El turno de chat en el servidor web lanzó una excepción")
            self.send("error", {"message": "Ocurrió un error al procesar el mensaje. Revisá los logs."})
        finally:
            self._busy = False

    async def _writer(self) -> None:
        queue = self._queue
        ws = self._ws
        if queue is None or ws is None:
            return
        while True:
            data = await queue.get()
            try:
                await ws.send_str(data)
            except Exception:  # noqa: BLE001 — socket caído; el loop de recepción lo detecta y limpia
                log.debug("No se pudo enviar un mensaje al navegador (socket cerrado)")
                return

    # --- confirmaciones desde el navegador ----------------------------------

    def resolve(self, request_id: str, answer: bool) -> None:
        """Resuelve una confirmación pendiente con la respuesta real del
        navegador. Seguro desde cualquier hilo, mismo patrón que
        `GuiConfirmationProvider.resolve`."""
        if self._loop is None:
            return
        future = self._pending.get(request_id)
        if future is None:
            return
        self._loop.call_soon_threadsafe(_set_result_if_pending, future, answer)

    async def confirm(self, message: str) -> bool:
        return await self._ask({"title": "Confirmación", "message": message})

    async def confirm_tool(
        self,
        *,
        tool_name: str,
        description: str,
        risk_level: Any,
        risk_label: str,
        details: str,
        parameters: dict[str, Any],
    ) -> bool:
        return await self._ask(
            {
                "title": "Confirmación de herramienta",
                "toolName": tool_name,
                "description": description,
                "riskLevel": int(risk_level),
                "riskLabel": risk_label,
                "details": details,
                "parameters": parameters,
            }
        )

    async def _ask(self, payload: dict[str, Any]) -> bool:
        if not self.connected or self._loop is None:
            # Sin navegador conectado no hay nadie que pueda autorizar nada
            # — negar es el único camino seguro (mismo criterio que
            # AutoDenyConfirmationProvider para automatizaciones).
            return False
        request_id = uuid.uuid4().hex
        future: asyncio.Future[bool] = self._loop.create_future()
        self._pending[request_id] = future
        self.send("confirm", {"requestId": request_id, **payload})
        try:
            return await future
        finally:
            self._pending.pop(request_id, None)


def _set_result_if_pending(future: asyncio.Future[bool], answer: bool) -> None:
    if not future.done():
        future.set_result(answer)


class BrowserConfirmationProvider:
    """Implementa el contrato `ConfirmationProvider` (`confirm(message) ->
    bool`) para el navegador, delegando en un `WebHub`. Se construye antes
    que el hub exista (mismo patrón que `GuiConfirmationProvider.attach`) y
    se conecta recién cuando el servidor está armado; sin hub conectado,
    confirma en `False` (no hay nadie que pueda autorizar)."""

    def __init__(self, hub: WebHub | None = None) -> None:
        self._hub = hub

    def attach(self, hub: WebHub) -> None:
        self._hub = hub

    async def confirm(self, message: str) -> bool:
        if self._hub is None:
            return False
        return await self._hub.confirm(message)

    async def confirm_tool(
        self,
        *,
        tool_name: str,
        description: str,
        risk_level: Any,
        risk_label: str,
        details: str,
        parameters: dict[str, Any],
    ) -> bool:
        if self._hub is None:
            return False
        return await self._hub.confirm_tool(
            tool_name=tool_name,
            description=description,
            risk_level=risk_level,
            risk_label=risk_label,
            details=details,
            parameters=parameters,
        )

    def resolve(self, request_id: str, answer: bool) -> None:
        if self._hub is not None:
            self._hub.resolve(request_id, answer)
