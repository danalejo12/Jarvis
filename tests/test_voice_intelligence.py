"""Tests para Fase 5 (Voice Intelligence) — estados, barge-in, stop()."""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.application.state import JarvisState, StateMachine


# ---------------------------------------------------------------------------
# JarvisState: nuevos estados
# ---------------------------------------------------------------------------


class TestNewStates:
    """Verifica que WAKE_DETECTED e INTERRUPTED existen y son válidos."""

    def test_wake_detected_exists(self):
        assert hasattr(JarvisState, "WAKE_DETECTED")
        assert JarvisState.WAKE_DETECTED == "wake_detected"

    def test_interrupted_exists(self):
        assert hasattr(JarvisState, "INTERRUPTED")
        assert JarvisState.INTERRUPTED == "interrupted"

    def test_wake_detected_from_idle(self):
        sm = StateMachine()
        sm.transition(JarvisState.WAKE_DETECTED)
        assert sm.status.state == JarvisState.WAKE_DETECTED

    def test_wake_detected_to_listening(self):
        sm = StateMachine()
        sm.transition(JarvisState.WAKE_DETECTED)
        sm.transition(JarvisState.LISTENING)
        assert sm.status.state == JarvisState.LISTENING

    def test_wake_detected_to_idle(self):
        sm = StateMachine()
        sm.transition(JarvisState.WAKE_DETECTED)
        sm.transition(JarvisState.IDLE)
        assert sm.status.state == JarvisState.IDLE

    def test_interrupted_from_speaking(self):
        sm = StateMachine()
        sm.transition(JarvisState.SPEAKING)
        sm.transition(JarvisState.INTERRUPTED)
        assert sm.status.state == JarvisState.INTERRUPTED

    def test_interrupted_to_listening(self):
        sm = StateMachine()
        sm.transition(JarvisState.SPEAKING)
        sm.transition(JarvisState.INTERRUPTED)
        sm.transition(JarvisState.LISTENING)
        assert sm.status.state == JarvisState.LISTENING

    def test_speaking_to_interrupted(self):
        sm = StateMachine()
        sm.transition(JarvisState.SPEAKING)
        sm.transition(JarvisState.INTERRUPTED)
        assert sm.status.state == JarvisState.INTERRUPTED

    def test_speaking_to_listening_directly(self):
        """SPEAKING -> LISTENING es válido (barge-in sin pasar por INTERRUPTED)."""
        sm = StateMachine()
        sm.transition(JarvisState.SPEAKING)
        sm.transition(JarvisState.LISTENING)
        assert sm.status.state == JarvisState.LISTENING

    def test_wake_detected_to_thinking(self):
        sm = StateMachine()
        sm.transition(JarvisState.WAKE_DETECTED)
        sm.transition(JarvisState.THINKING)
        assert sm.status.state == JarvisState.THINKING

    def test_wake_detected_to_speaking(self):
        sm = StateMachine()
        sm.transition(JarvisState.WAKE_DETECTED)
        sm.transition(JarvisState.SPEAKING)
        assert sm.status.state == JarvisState.SPEAKING


# ---------------------------------------------------------------------------
# StateMachine: ERROR sigue siendo escape universal
# ---------------------------------------------------------------------------


class TestErrorEscape:
    """ERROR sigue siendo siempre permitido (no importa el estado actual)."""

    def test_error_from_wake_detected(self):
        sm = StateMachine()
        sm.transition(JarvisState.WAKE_DETECTED)
        sm.transition(JarvisState.ERROR)
        assert sm.status.state == JarvisState.ERROR

    def test_error_from_interrupted(self):
        sm = StateMachine()
        sm.transition(JarvisState.SPEAKING)
        sm.transition(JarvisState.INTERRUPTED)
        sm.transition(JarvisState.ERROR)
        assert sm.status.state == JarvisState.ERROR
