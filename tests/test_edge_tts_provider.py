from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from app.voice.tts import edge_provider as provider_module
from app.voice.tts.edge_provider import EdgeTTSProvider


class _FakeCommunicate:
    calls: list[tuple[str, str, str]] = []

    def __init__(self, text: str, voice: str, rate: str = "+0%", **kwargs: Any) -> None:
        self._text = text
        self._voice = voice
        self._rate = rate

    async def save(self, path: str) -> None:
        type(self).calls.append((self._text, self._voice, self._rate))
        Path(path).write_bytes(b"fake-mp3-bytes")


@pytest.fixture(autouse=True)
def patch_edge_tts(monkeypatch):
    _FakeCommunicate.calls = []
    monkeypatch.setattr(provider_module.edge_tts, "Communicate", _FakeCommunicate)
    played: list[Path] = []
    monkeypatch.setattr(provider_module.EdgeTTSProvider, "_play", staticmethod(lambda ruta: played.append(ruta)))
    return played


async def test_speak_synthesizes_with_the_configured_voice_and_plays_the_file(patch_edge_tts):
    provider = EdgeTTSProvider(voice="es-MX-JorgeNeural")

    await provider.speak("Hola, soy JARVIS.")

    assert _FakeCommunicate.calls == [("Hola, soy JARVIS.", "es-MX-JorgeNeural", "+0%")]
    assert len(patch_edge_tts) == 1
    assert patch_edge_tts[0].suffix == ".mp3"


async def test_speak_removes_the_temp_file_after_playing(patch_edge_tts):
    provider = EdgeTTSProvider()

    await provider.speak("Hola")

    ruta = patch_edge_tts[0]
    assert not ruta.exists()


async def test_speak_with_empty_text_does_nothing(patch_edge_tts):
    provider = EdgeTTSProvider()

    await provider.speak("   ")

    assert _FakeCommunicate.calls == []
    assert patch_edge_tts == []
