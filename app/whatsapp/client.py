"""Cliente HTTP del bridge de WhatsApp (`whatsapp/bridge.js`).

JARVIS no toca la red de WhatsApp directamente: habla por HTTP local con el
proceso Node, que es quien mantiene la sesión de Baileys. El cliente
entiende la envoltura del bridge (`{ ok: true, data }` / `{ ok: false,
error }`) y levanta `WhatsAppBridgeError` ante cualquier problema de
transporte o de protocolo — los llamadores (service y tools) deciden cómo
presentarlo.
"""
from __future__ import annotations

import json
from typing import Any, Callable

import aiohttp

from app.core.logging_setup import get_logger

log = get_logger("whatsapp_client")

_DEFAULT_TIMEOUT_SECONDS = 3.0


class WhatsAppBridgeError(RuntimeError):
    """Error de transporte o protocolo al hablar con el bridge de Node."""


class WhatsAppBridgeClient:
    """Cliente del bridge local de WhatsApp.

    `host`/`port` apuntan al proceso Node (`WHATSAPP_BRIDGE_PORT`, default
    8650). `session_factory` es inyectable para tests: si se provee, el
    cliente usará esa fábrica en cada request (un falso `aiohttp`), sin
    abrir sesiones reales.
    """

    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = 8650,
        *,
        session_factory: Callable[[], Any] | None = None,
        timeout: float = _DEFAULT_TIMEOUT_SECONDS,
        base_url: str | None = None,
        token: str = "",
    ) -> None:
        self._base = (base_url or f"http://{host}:{port}").rstrip("/")
        self._session_factory = session_factory
        self._timeout = timeout
        self._token = token

    # --- API pública ------------------------------------------------------

    async def status(self) -> dict[str, Any]:
        """Estado actual del bridge: stage, connected, phone, bufferLen..."""
        return await self._request("GET", "/status")

    async def health(self) -> bool:
        """True si el bridge responde y tiene una sesión de Baileys viva.

        Los errores de transporte no se propagan: el healthcheck se usa en
        el polling de arranque del `WhatsAppBridgeService`, donde un
        "todavía no responde" es un resultado normal de la primera vuelta.
        """
        try:
            data = await self.status()
        except WhatsAppBridgeError:
            return False
        return bool(data.get("healthy", False))

    async def send(self, to: str, text: str) -> dict[str, Any]:
        """Envía un mensaje de texto real. Devuelve el ID del mensaje."""
        return await self._request("POST", "/send", payload={"to": to, "text": text}, timeout=60)

    async def qr(self) -> dict[str, Any]:
        """QR pendiente de escanear (string) + stage del bridge."""
        return await self._request("GET", "/qr")

    async def messages(self) -> dict[str, Any]:
        """Mensajes entrantes recientes (buffer del bridge)."""
        return await self._request("GET", "/messages")

    async def logout(self) -> dict[str, Any]:
        """Desvincula la sesión de WhatsApp actual."""
        return await self._request("POST", "/logout")

    async def message_action(self, to: str, identifier: str, action: str, text: str = "") -> dict[str, Any]:
        return await self._request("POST", "/message-action", payload={"to": to, "id": identifier, "action": action, "text": text}, timeout=60)

    async def send_file(self, to: str, data: str, filename: str, mimetype: str, caption: str = "") -> dict[str, Any]:
        return await self._request("POST", "/send-file", payload={"to": to, "data": data, "filename": filename, "mimetype": mimetype, "caption": caption}, timeout=120)

    # --- transporte ---------------------------------------------------------

    async def _request(self, method: str, path: str, *, payload: dict[str, Any] | None = None,
                       timeout: float | None = None) -> dict[str, Any]:
        session = self._session_factory() if self._session_factory is not None else aiohttp.ClientSession()
        try:
            extra = {"headers": {"Authorization": "Bearer " + self._token}} if self._token else {}
            if method == "GET":
                async with session.get(
                    self._base + path, timeout=aiohttp.ClientTimeout(total=timeout or self._timeout), **extra
                ) as resp:
                    return await self._read(resp)
            async with session.post(
                self._base + path, json=payload, timeout=aiohttp.ClientTimeout(total=timeout or self._timeout), **extra
            ) as resp:
                return await self._read(resp)
        except TimeoutError as exc:
            message = ("La solicitud expiró y el resultado del envío/acción es desconocido. "
                       "No la repitas automáticamente; comprueba el estado y si el mensaje llegó.") if method == "POST" else "El puente de WhatsApp no respondió a tiempo."
            raise WhatsAppBridgeError(message) from exc
        except aiohttp.ClientError as exc:
            raise WhatsAppBridgeError(f"No se pudo contactar el bridge de WhatsApp ({exc}).") from exc
        finally:
            if self._session_factory is None:
                await session.close()

    async def _read(self, resp: Any) -> dict[str, Any]:
        try:
            body = await resp.json()
        except (ValueError, json.JSONDecodeError):
            raise WhatsAppBridgeError("El bridge de WhatsApp respondió con JSON inválido.") from None
        if not isinstance(body, dict):
            raise WhatsAppBridgeError("El bridge de WhatsApp respondió con un formato inesperado.")
        if not body.get("ok", False):
            raise WhatsAppBridgeError(str(body.get("error") or "Error desconocido del bridge de WhatsApp."))
        return body.get("data") or {}
