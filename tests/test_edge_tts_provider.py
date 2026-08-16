from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from app.voice.tts import edge_provider as provider_module
from app.voice.tts.edge_provider import EdgeTTSProvider


class _FakeCommunicate:
    calls: list[tuple[str, str, str, str]] = []
    boundaries: list[tuple[int, int, str]] = []  # (offset_ticks, duration_ticks, word)

    def __init__(self, text: str, voice: str, rate: str = "+0%", boundary: str = "SentenceBoundary", **kwargs: Any) -> None:
        self._text = text
        self._voice = voice
        self._rate = rate
        self._boundary = boundary

    async def stream(self):
        type(self).calls.append((self._text, self._voice, self._rate, self._boundary))
        for offset, duration, word in type(self).boundaries:
            yield {"type": "WordBoundary", "offset": offset, "duration": duration, "text": word}
        yield {"type": "audio", "data": b"fake-mp3-bytes"}


@pytest.fixture
def patch_edge_tts(monkeypatch):
    _FakeCommunicate.calls = []
    _FakeCommunicate.boundaries = []
    monkeypatch.setattr(provider_module.edge_tts, "Communicate", _FakeCommunicate)
    played: list[tuple[Path, list, Any]] = []
    monkeypatch.setattr(
        provider_module.EdgeTTSProvider,
        "_play",
        staticmethod(lambda ruta, boundaries=None, on_word=None: played.append((ruta, boundaries, on_word))),
    )
    return played


async def test_speak_synthesizes_with_the_configured_voice_and_plays_the_file(patch_edge_tts):
    provider = EdgeTTSProvider(voice="es-MX-JorgeNeural")

    await provider.speak("Hola, soy JARVIS.")

    assert _FakeCommunicate.calls == [("Hola, soy JARVIS.", "es-MX-JorgeNeural", "+0%", "WordBoundary")]
    assert len(patch_edge_tts) == 1
    assert patch_edge_tts[0][0].suffix == ".mp3"


async def test_speak_removes_the_temp_file_after_playing(patch_edge_tts):
    provider = EdgeTTSProvider()

    await provider.speak("Hola")

    ruta = patch_edge_tts[0][0]
    assert not ruta.exists()


async def test_speak_with_empty_text_does_nothing(patch_edge_tts):
    provider = EdgeTTSProvider()

    await provider.speak("   ")

    assert _FakeCommunicate.calls == []
    assert patch_edge_tts == []


async def test_speak_collects_word_boundaries_in_order_converted_to_seconds(patch_edge_tts):
    # offsets/duraciones de edge-tts vienen en ticks de 100ns (10_000_000 =
    # 1s) — verificado en vivo contra el paquete real instalado.
    _FakeCommunicate.boundaries = [
        (1_000_000, 3_625_000, "Hola"),
        (7_500_000, 2_875_000, "mundo"),
    ]
    provider = EdgeTTSProvider()

    await provider.speak("Hola mundo")

    _ruta, boundaries, _on_word = patch_edge_tts[0]
    assert boundaries == [
        pytest.approx((0.1, 0.3625, "Hola")),
        pytest.approx((0.75, 0.2875, "mundo")),
    ]


async def test_speak_passes_on_word_through_to_play(patch_edge_tts):
    provider = EdgeTTSProvider()
    callback = lambda word: None  # noqa: E731

    await provider.speak("Hola", on_word=callback)

    _ruta, _boundaries, on_word = patch_edge_tts[0]
    assert on_word is callback


async def test_play_falls_back_to_blocking_play_wait_without_boundaries(monkeypatch):
    # Sin WordBoundary (voz que no las emite, o on_word=None): debe usar el
    # camino original, bloqueante, "play ... wait".
    sent: list[str] = []

    class _FakeWinmm:
        def mciSendStringW(self, command, *_args):
            sent.append(command)

    monkeypatch.setattr(provider_module.ctypes, "windll", type("W", (), {"winmm": _FakeWinmm()})())

    EdgeTTSProvider._play(Path("fake.mp3"), boundaries=[], on_word=None)

    assert any("play" in c and "wait" in c for c in sent)


async def test_play_replays_word_boundary_schedule_and_calls_on_word(monkeypatch):
    sent: list[str] = []

    class _FakeWinmm:
        def mciSendStringW(self, command, *_args):
            sent.append(command)

    monkeypatch.setattr(provider_module.ctypes, "windll", type("W", (), {"winmm": _FakeWinmm()})())
    monkeypatch.setattr(provider_module.time, "sleep", lambda _s: None)

    words: list[str] = []
    EdgeTTSProvider._play(
        Path("fake.mp3"),
        boundaries=[(0.0, 0.1, "Hola"), (0.2, 0.1, "mundo")],
        on_word=words.append,
    )

    assert words == ["Hola", "mundo"]
    # sin "wait": la reproducción no debe bloquear mientras se emite on_word
    assert any(c.startswith("play ") for c in sent)
    assert not any("play" in c and "wait" in c for c in sent)
