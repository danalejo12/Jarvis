"""Local voice must never depend on Edge connectivity."""
from __future__ import annotations

import io
import wave
from types import SimpleNamespace

import pytest


async def test_telegram_local_voice_never_calls_edge(monkeypatch):
    from app.interfaces.telegram import synthesize_voice
    from app.voice.tts import file_synthesis

    calls = []
    monkeypatch.setenv("TTS_PROVIDER", "local")
    monkeypatch.setattr(file_synthesis, "_synthesize_local", lambda text, language: calls.append((text, language)) or b"local-mp3")
    monkeypatch.setattr("edge_tts.Communicate", lambda *a, **k: pytest.fail("Local speech contacted Edge"))
    assert await synthesize_voice("Hola", "es-MX-JorgeNeural") == b"local-mp3"
    assert calls == [("Hola", "es")]


async def test_web_local_voice_never_calls_edge(monkeypatch):
    from app.server.voice import WebVoice
    from app.voice.tts import file_synthesis

    monkeypatch.setenv("TTS_PROVIDER", "local")
    monkeypatch.setattr(file_synthesis, "_synthesize_local", lambda text, language: b"local-mp3")
    monkeypatch.setattr("edge_tts.Communicate", lambda *a, **k: pytest.fail("Local speech contacted Edge"))
    assert await WebVoice().synthesize("Hola") == b"local-mp3"


async def test_local_failure_does_not_fallback_to_remote(monkeypatch):
    from app.voice.tts import file_synthesis

    def unavailable(*args):
        raise RuntimeError("No hay voz española instalada")

    monkeypatch.setattr(file_synthesis, "_synthesize_local", unavailable)
    monkeypatch.setattr("edge_tts.Communicate", lambda *a, **k: pytest.fail("Local failure contacted Edge"))
    with pytest.raises(RuntimeError, match="voz española"):
        await file_synthesis.synthesize_mp3("Hola", provider="local")


def test_wav_to_mp3_produces_decodable_audio(tmp_path):
    import av
    from app.voice.tts.file_synthesis import _wav_to_mp3

    path = tmp_path / "speech.wav"
    with wave.open(str(path), "wb") as output:
        output.setnchannels(1)
        output.setsampwidth(2)
        output.setframerate(22050)
        output.writeframes(b"\0\0" * 22050)
    data = _wav_to_mp3(path)
    with av.open(io.BytesIO(data), format="mp3") as audio:
        frames = list(audio.decode(audio=0))
    assert len(data) > 1000
    assert sum(frame.samples / frame.sample_rate for frame in frames) >= 0.9


async def test_unknown_voice_provider_is_rejected():
    from app.voice.tts.file_synthesis import synthesize_mp3

    with pytest.raises(ValueError, match="TTS"):
        await synthesize_mp3("Hola", provider="unknown")


def test_sapi_timeout_purges_speech_and_closes_stream(monkeypatch, tmp_path):
    import pythoncom
    import win32com.client
    from app.voice.tts.file_synthesis import _sapi_to_wav

    events = []
    spanish = SimpleNamespace(GetAttribute=lambda name: "C0A")
    speaker = SimpleNamespace(
        GetVoices=lambda: [spanish],
        Speak=lambda text, flags: events.append((text, flags)),
        WaitUntilDone=lambda timeout: False,
    )
    stream = SimpleNamespace(
        Open=lambda *args: events.append("open"),
        Close=lambda: events.append("close"),
    )
    monkeypatch.setattr(pythoncom, "CoInitialize", lambda: events.append("init"))
    monkeypatch.setattr(pythoncom, "CoUninitialize", lambda: events.append("uninit"))
    monkeypatch.setattr(win32com.client, "Dispatch", lambda name: speaker if name.endswith("SpVoice") else stream)
    with pytest.raises(TimeoutError, match="30 segundos"):
        _sapi_to_wav("Hola <Dani>", tmp_path / "test.wav", "es")
    assert events == ["init", "open", ("Hola <Dani>", 17), ("", 2), "close", "uninit"]
    assert speaker.AudioOutputStream is stream


def test_sapi_missing_language_releases_com_without_speaking(monkeypatch, tmp_path):
    import pythoncom
    import win32com.client
    from app.voice.tts.file_synthesis import _sapi_to_wav

    events = []
    speaker = SimpleNamespace(GetVoices=lambda: [SimpleNamespace(GetAttribute=lambda name: "409")])
    monkeypatch.setattr(pythoncom, "CoInitialize", lambda: events.append("init"))
    monkeypatch.setattr(pythoncom, "CoUninitialize", lambda: events.append("uninit"))
    monkeypatch.setattr(win32com.client, "Dispatch", lambda name: speaker)
    with pytest.raises(RuntimeError, match="voz local"):
        _sapi_to_wav("Hola", tmp_path / "test.wav", "es")
    assert events == ["init", "uninit"]


def test_spanish_locale_matching_accepts_regions():
    from app.voice.tts.file_synthesis import _matches_language

    assert _matches_language("409;C0A", "es-MX")
    assert _matches_language("80A", "es")
    assert not _matches_language("409", "es")
