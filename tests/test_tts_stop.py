"""Tests para stop() en TTS providers (Fase 5)."""

from __future__ import annotations

import asyncio
import threading
from unittest.mock import MagicMock, patch

import pytest

from app.interfaces.tts_provider import TextToSpeechProvider


class TestTTSProviderStop:
    """Verifica que la interfaz ABC tiene stop() y que los providers la implementan."""

    def test_interface_has_stop(self):
        """TextToSpeechProvider ABC debe tener stop() como método abstracto."""
        assert hasattr(TextToSpeechProvider, "stop")

    def test_stop_is_abstract(self):
        """stop() debe ser abstractmethod."""
        import inspect
        assert getattr(TextToSpeechProvider.stop, "__isabstractmethod__", False)

    def test_minimal_subclass_with_stop(self):
        """Un subclase mínima que implementa speak+stop compila y instancia."""
        class FakeTTS(TextToSpeechProvider):
            async def speak(self, text, on_word=None):
                pass
            async def stop(self):
                pass
        tts = FakeTTS()
        assert tts is not None

    @pytest.mark.asyncio
    async def test_stop_is_coroutine(self):
        """stop() debe ser async (coroutine)."""
        class FakeTTS(TextToSpeechProvider):
            async def speak(self, text, on_word=None):
                pass
            async def stop(self):
                pass
        tts = FakeTTS()
        result = tts.stop()
        assert asyncio.iscoroutine(result)
        await result


class TestEdgeTTSStop:
    """Tests para EdgeTTSProvider.stop() con mocks."""

    @pytest.mark.asyncio
    async def test_stop_sets_event(self):
        with patch("app.voice.tts.edge_provider.edge_tts"):
            from app.voice.tts.edge_provider import EdgeTTSProvider
            provider = EdgeTTSProvider()
            assert not provider._stop_event.is_set()
            await provider.stop()
            assert provider._stop_event.is_set()

    @pytest.mark.asyncio
    async def test_stop_no_op_when_not_playing(self):
        with patch("app.voice.tts.edge_provider.edge_tts"):
            from app.voice.tts.edge_provider import EdgeTTSProvider
            provider = EdgeTTSProvider()
            # No current alias — should not crash
            await provider.stop()
            assert provider._stop_event.is_set()


class TestSapiTTSStop:
    """Tests para SapiTTSProvider.stop() con mocks."""

    @pytest.mark.asyncio
    async def test_stop_sets_event(self):
        with patch("app.voice.tts.sapi_provider.pyttsx3"):
            from app.voice.tts.sapi_provider import SapiTTSProvider
            provider = SapiTTSProvider()
            assert not provider._stop_event.is_set()
            await provider.stop()
            assert provider._stop_event.is_set()

    @pytest.mark.asyncio
    async def test_stop_no_op_when_no_engine(self):
        with patch("app.voice.tts.sapi_provider.pyttsx3"):
            from app.voice.tts.sapi_provider import SapiTTSProvider
            provider = SapiTTSProvider()
            provider._current_engine = None
            await provider.stop()  # should not crash
            assert provider._stop_event.is_set()
