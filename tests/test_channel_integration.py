from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.application.controller import ApplicationController
from app.application.state import JarvisState
from app.security.channel_confirmation import ChannelConfirmationProvider


async def test_permissions_follow_origin_and_unknown_channel_denies():
    web, telegram = SimpleNamespace(confirm=AsyncMock(return_value=True)), SimpleNamespace(confirm=AsyncMock(return_value=False))
    routing = ChannelConfirmationProvider(web)
    routing.register("telegram", telegram)
    with routing.bind("telegram"):
        task = asyncio.create_task(routing.confirm("t"))
    assert await routing.confirm("w") is True
    assert await task is False
    web.confirm.assert_awaited_once_with("w")
    telegram.confirm.assert_awaited_once_with("t")
    with routing.bind("unknown"):
        assert await routing.confirm("denied") is False


async def test_two_channels_share_one_serialized_conversation():
    entered, released = asyncio.Event(), asyncio.Event()
    messages = []
    async def think(text, **kwargs):
        messages.append(text)
        if text == "telegram":
            entered.set()
            await released.wait()
        return ";".join(messages)
    core = SimpleNamespace(think=think, new_chat=lambda: messages.clear())
    controller = ApplicationController(core)
    first = asyncio.create_task(controller.send_message("telegram"))
    await entered.wait()
    second = asyncio.create_task(controller.send_message("web"))
    await asyncio.sleep(0)
    assert messages == ["telegram"] and controller.busy
    with pytest.raises(RuntimeError):
        controller.new_chat()
    released.set()
    assert await first == "telegram"
    assert await second == "telegram;web"
    assert [m["role"] for m in controller.conversation] == ["user", "assistant", "user", "assistant"]
    controller.new_chat()
    assert controller.conversation == []


async def test_cancelled_turn_releases_shared_controller():
    entered = asyncio.Event()
    async def think(text):
        if text == "cancel":
            entered.set()
            await asyncio.Event().wait()
        return "ok"
    controller = ApplicationController(SimpleNamespace(think=think))
    task = asyncio.create_task(controller.send_message("cancel"))
    await entered.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert not controller.busy and controller.get_state().state == JarvisState.IDLE
    assert await controller.send_message("next") == "ok"


async def test_telegram_turn_is_visible_in_real_websocket_history(tmp_path):
    from aiohttp.test_utils import TestClient, TestServer
    from app.ai.context import ConversationContext
    from app.ai.jarvis_core import JarvisCore
    from app.application.events import EventBus
    from app.database.db import init_db
    from app.interfaces.llm_provider import LLMResponse
    from app.interfaces.telegram import TelegramInterface
    from app.server.app import WebServer
    from app.server.hub import WebHub
    from tests.test_server_app import FakeVoice
    from tests.test_telegram_cowork import _update

    class Provider:
        async def generate(self, messages, tools=None):
            return LLMResponse(content=";".join(m.content for m in messages if m.role == "user"))
    database = tmp_path / "test.db"
    init_db(database)
    core = JarvisCore(Provider(), ConversationContext(database))
    bus = EventBus()
    controller = ApplicationController(core, event_bus=bus)
    telegram = TelegramInterface("T", controller, allowed_users={1})
    await telegram._process(_update(), "telegram-context", by_voice=False)
    server = WebServer(settings=SimpleNamespace(), controller=controller, hub=WebHub(), voice=FakeVoice(), event_bus=bus, hello_config={}, provider_status=lambda: [])
    server._wire_events()
    client = TestClient(TestServer(server.app))
    await client.start_server()
    try:
        async with client.ws_connect("/ws") as ws:
            assert (await ws.receive_json())["type"] == "hello"
            history = await ws.receive_json()
            assert history["messages"][0]["text"] == "telegram-context"
            await ws.receive_json()  # status
            await ws.receive_json()  # activity
            await ws.send_json({"type": "chat", "text": "web-context"})
            while True:
                event = await asyncio.wait_for(ws.receive_json(), timeout=5)
                if event["type"] == "message" and event.get("role") == "assistant":
                    assert event["text"] == "telegram-context;web-context"
                    break
    finally:
        await client.close()
        await core.close()
