"""Tests del cliente HTTP del bridge de WhatsApp (Etapa 3 — Second Brain 5.0).

Nunca hay HTTP real ni sesiones de WhatsApp reales: el `session_factory`
inyectable devuelve un falso `aiohttp` que responde con las envolturas del
bridge. Cobertura de líneas y ramas 100% en `app/whatsapp/client.py`.
"""
from __future__ import annotations

import json

import aiohttp
import pytest

from app.whatsapp.client import WhatsAppBridgeClient, WhatsAppBridgeError


class _FakeResponse:
    def __init__(self, payload=None, *, raw=None, json_error=None) -> None:
        self._payload = payload
        self._raw = raw
        self._json_error = json_error

    async def json(self):
        if self._json_error is not None:
            raise self._json_error
        if self._raw is not None:
            return self._raw
        return self._payload


class _FakeHttpCtx:
    """El request de aiohttp real es un `_RequestContextManager` (awaitable
    Y context manager async). El falso replica ese contrato mínimo."""

    def __init__(self, response) -> None:
        self._response = response

    async def __aenter__(self):
        return self._response

    async def __aexit__(self, *args):
        return False


class _FakeSession:
    """Falso aiohttp: registra las llamadas y responde con el handler dado."""

    def __init__(self, handler) -> None:
        self._handler = handler
        self.gets: list[tuple[str, dict]] = []
        self.posts: list[tuple[str, dict]] = []
        self.closed = False

    def get(self, url, *, timeout=None):
        self.gets.append((url, {"timeout": timeout}))
        return _FakeHttpCtx(self._handler("GET", url, None))

    def post(self, url, *, json=None, timeout=None):
        self.posts.append((url, {"json": json, "timeout": timeout}))
        return _FakeHttpCtx(self._handler("POST", url, json))

    async def close(self) -> None:
        self.closed = True


def _client(handler):
    return WhatsAppBridgeClient(
        host="127.0.0.1",
        port=8650,
        session_factory=lambda: _FakeSession(handler),
        timeout=0.5,
    )


def _ok(data):
    return _FakeResponse({"ok": True, "data": data})


@pytest.mark.asyncio
async def test_status_returns_data():
    client = _client(lambda method, url, payload: _ok({"stage": "connected", "phone": "54911"}))

    data = await client.status()

    assert data["stage"] == "connected"
    assert data["phone"] == "54911"


@pytest.mark.asyncio
async def test_status_uses_get_on_health_path():
    urls: list[str] = []
    client = _client(
        lambda method, url, payload: (urls.append(url) or _ok({"healthy": True}))
    )

    await client.status()

    assert urls == ["http://127.0.0.1:8650/status"]


@pytest.mark.asyncio
async def test_send_posts_payload_and_returns_id():
    seen: list[dict] = []
    client = _client(
        lambda method, url, payload: (seen.append({"url": url, "json": payload}) or _ok({"id": "ABC123"}))
    )

    data = await client.send("+5491122334455", "hola jarvis")

    assert data["id"] == "ABC123"
    assert seen[0]["url"] == "http://127.0.0.1:8650/send"
    assert seen[0]["json"] == {"to": "+5491122334455", "text": "hola jarvis"}


@pytest.mark.asyncio
async def test_qr_messages_and_logout_endpoints():
    client = _client(lambda method, url, payload: _ok({"whatever": "yes"}))

    assert (await client.qr())["whatever"] == "yes"
    assert (await client.messages())["whatever"] == "yes"
    assert (await client.logout())["whatever"] == "yes"


@pytest.mark.asyncio
async def test_envelope_error_raises_with_bridge_message():
    client = _client(lambda method, url, payload: _FakeResponse({"ok": False, "error": "boom"}))

    with pytest.raises(WhatsAppBridgeError, match="boom"):
        await client.status()


@pytest.mark.asyncio
async def test_envelope_error_without_message_uses_fallback():
    client = _client(lambda method, url, payload: _FakeResponse({"ok": False}))

    with pytest.raises(WhatsAppBridgeError, match="Error desconocido"):
        await client.status()


@pytest.mark.asyncio
async def test_invalid_json_raises():
    client = _client(
        lambda method, url, payload: _FakeResponse(None, json_error=json.JSONDecodeError("x", "y", 1))
    )

    with pytest.raises(WhatsAppBridgeError, match="JSON inválido"):
        await client.status()


@pytest.mark.asyncio
async def test_non_dict_body_raises():
    client = _client(lambda method, url, payload: _FakeResponse(None, raw=[1, 2, 3]))

    with pytest.raises(WhatsAppBridgeError, match="formato inesperado"):
        await client.status()


@pytest.mark.asyncio
async def test_connection_error_raises_whatsapp_error():
    def failing(method, url, payload):
        raise aiohttp.ClientConnectionError("connection refused")

    client = _client(failing)

    with pytest.raises(WhatsAppBridgeError, match="No se pudo contactar"):
        await client.status()


@pytest.mark.asyncio
async def test_health_true_when_healthy():
    client = _client(lambda method, url, payload: _ok({"healthy": True}))

    assert await client.health() is True


@pytest.mark.asyncio
async def test_health_false_when_bridge_says_unhealthy():
    client = _client(lambda method, url, payload: _ok({"healthy": False}))

    assert await client.health() is False


@pytest.mark.asyncio
async def test_health_false_when_health_key_missing():
    client = _client(lambda method, url, payload: _ok({"stage": "starting"}))

    assert await client.health() is False


@pytest.mark.asyncio
async def test_health_false_when_connection_fails():
    def failing(method, url, payload):
        raise aiohttp.ClientConnectionError("nope")

    client = _client(failing)

    assert await client.health() is False


@pytest.mark.asyncio
async def test_creates_and_closes_own_session_when_no_factory(monkeypatch):
    session = _FakeSession(lambda method, url, payload: _ok({"healthy": True}))

    class _Patched:
        def __call__(self):
            return session

    monkeypatch.setattr("app.whatsapp.client.aiohttp.ClientSession", _Patched())
    client = WhatsAppBridgeClient(host="127.0.0.1", port=8650, session_factory=None, timeout=0.5)

    assert await client.health() is True
    # Sin factory, el cliente abrió y cerró su propia sesión.
    assert session.closed is True


@pytest.mark.asyncio
async def test_factory_session_is_not_closed_by_client():
    sessions: list[_FakeSession] = []

    def handler(method, url, payload):
        return _ok({"healthy": True})

    def factory():
        item = _FakeSession(handler)
        sessions.append(item)
        return item

    client = WhatsAppBridgeClient(host="127.0.0.1", port=8650, session_factory=factory, timeout=0.5)

    assert await client.health() is True
    assert sessions[0].closed is False  # la sesión la gestiona el inyector