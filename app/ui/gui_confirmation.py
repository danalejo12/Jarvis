from __future__ import annotations

import asyncio
import json
import uuid
from typing import Any, Protocol


class _EvaluatesJs(Protocol):
    def evaluate_js(self, script: str) -> Any: ...


class GuiConfirmationProvider:
    """Pide confirmación mostrando un modal en la interfaz gráfica en vez de
    la consola. `confirm()` no bloquea el hilo — crea un `Future` en el loop
    de `JarvisWindow`, le pide a la UI que muestre el modal, y espera a que
    `resolve()` lo resuelva cuando el usuario hace clic en Sí/No (llamada que
    llega desde el hilo del bridge JS, por eso usa `call_soon_threadsafe`).

    Se construye sin `window`/`loop` (que todavía no existen cuando se arma
    `PermissionManager`) y se conecta después vía `attach()`, una vez que
    `JarvisWindow` arrancó de verdad.
    """

    def __init__(self) -> None:
        self._window: _EvaluatesJs | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._pending: dict[str, asyncio.Future[bool]] = {}

    def attach(self, window: _EvaluatesJs, loop: asyncio.AbstractEventLoop) -> None:
        self._window = window
        self._loop = loop

    async def confirm(self, message: str) -> bool:
        if self._window is None or self._loop is None:
            raise RuntimeError("GuiConfirmationProvider no está conectado a una ventana todavía.")

        request_id = uuid.uuid4().hex
        future: asyncio.Future[bool] = self._loop.create_future()
        self._pending[request_id] = future
        self._window.evaluate_js(
            f"window.jarvisUI.showConfirm({json.dumps(request_id)}, {json.dumps(message)})"
        )
        try:
            return await future
        finally:
            self._pending.pop(request_id, None)

    def resolve(self, request_id: str, answer: bool) -> None:
        """Llamado desde el bridge JS (hilo del webview) cuando el usuario
        responde el modal."""
        future = self._pending.get(request_id)
        if future is None or self._loop is None:
            return
        self._loop.call_soon_threadsafe(_set_result_if_pending, future, answer)


def _set_result_if_pending(future: asyncio.Future[bool], answer: bool) -> None:
    if not future.done():
        future.set_result(answer)
