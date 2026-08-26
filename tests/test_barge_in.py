"""Tests para barge-in en ApplicationController (Fase 5)."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest

from app.application.controller import ApplicationController
from app.application.events import EventBus
from app.application.state import JarvisState


def _make_controller(speak_fn=None):
    core = MagicMock()
    core.think = AsyncMock(return_value="ok")
    bus = EventBus()
    return ApplicationController(core, event_bus=bus, speak=speak_fn)


class TestBargeIn:
    """Tests para el método barge_in() del controller."""

    @pytest.mark.asyncio
    async def test_barge_in_from_speaking(self):
        ctrl = _make_controller()
        ctrl._set(JarvisState.SPEAKING, "test")
        result = await ctrl.barge_in()
        assert result is True
        assert ctrl.get_state().state == JarvisState.INTERRUPTED

    @pytest.mark.asyncio
    async def test_barge_in_from_idle(self):
        ctrl = _make_controller()
        result = await ctrl.barge_in()
        assert result is False
        assert ctrl.get_state().state == JarvisState.IDLE

    @pytest.mark.asyncio
    async def test_barge_in_from_listening(self):
        ctrl = _make_controller()
        ctrl._set(JarvisState.LISTENING, "test")
        result = await ctrl.barge_in()
        assert result is False
        assert ctrl.get_state().state == JarvisState.LISTENING

    @pytest.mark.asyncio
    async def test_barge_in_publishes_event(self):
        ctrl = _make_controller()
        ctrl._set(JarvisState.SPEAKING, "test")
        seen = []
        ctrl.events.subscribe("speaking.interrupted", lambda e: seen.append(e))
        await ctrl.barge_in()
        assert len(seen) == 1
        assert seen[0].type == "speaking.interrupted"

    @pytest.mark.asyncio
    async def test_barge_in_then_listening(self):
        """Flujo completo: SPEAKING -> INTERRUPTED -> LISTENING."""
        ctrl = _make_controller()
        ctrl._set(JarvisState.SPEAKING, "test")
        await ctrl.barge_in()
        assert ctrl.get_state().state == JarvisState.INTERRUPTED
        ctrl._set(JarvisState.LISTENING, "start listening")
        assert ctrl.get_state().state == JarvisState.LISTENING
