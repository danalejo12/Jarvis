"""Tests de `WebVoice` (app/server/voice.py) — STT/TTS para el navegador.

Whisper (faster-whisper) y Edge TTS se simulan con dobles: los tests no
descargaron modelos ni hacen red.
"""

from __future__ import annotations

import sys
from types import SimpleNamespace

import pytest

if sys.platform == "win32":
    # faster_whisper está instalado en el entorno de desarrollo; el import
    # a nivel de módulo sirve para monkeypatchear sus símbolos.
    import faster_whisper  # noqa: F401


class _FakeModel:
    def __init__(self) -> None:
        self.transcribe_calls: list[tuple[object, str]] = []

    def transcribe(self, audio, language: str):
        self.transcribe_calls.append((audio, language))
        segments = [SimpleNamespace(text="hola"), SimpleNamespace(text=" mundo ")]
        return iter(segments), SimpleNamespace()

    def empty_transcribe(self, audio, language: str):
        return iter([]), SimpleNamespace()


def _patch_whisper_model(monkeypatch) -> None:
    def _factory(model_size: str, **kwargs):
        return _FakeModel()
    monkeypatch.setattr(faster_whisper, "WhisperModel", _factory)


def _patch_decode_audio(monkeypatch, *, empty: bool = False):
    def _decode(path: str):
        if empty:
            return SimpleNamespace(size=0)
        return SimpleNamespace(size=100)
    monkeypatch.setattr(faster_whisper.audio, "decode_audio", _decode)


def _make_voice(**kwargs) -> object:
    from app.server.voice import WebVoice

    return WebVoice(**kwargs)


# --- construcción y carga ------------------------------------------------------


def test_webvoice_defaults():
    voice = _make_voice()
    assert voice._model_size == "base"
    assert voice._language == "es"
    assert voice._voice == "es-MX-JorgeNeural"
    assert voice._model is None


def test_webvoice_custom_params():
    voice = _make_voice(model_size="small", language="en", voice="en-US-AriaNeural", rate="+10%")
    assert voice._model_size == "small"
    assert voice._language == "en"
    assert voice._voice == "en-US-AriaNeural"
    assert voice._rate == "+10%"


def test_ensure_model_loads_once(monkeypatch):
    _patch_whisper_model(monkeypatch)
    voice = _make_voice()

    assert voice._model is None
    first = voice._ensure_model()
    second = voice._ensure_model()
    assert first is second is not None
    assert voice._model is first


def test_ensure_model_reports_missing_dependency(monkeypatch):
    monkeypatch.setitem(sys.modules, "faster_whisper", None)
    voice = _make_voice()

    with pytest.raises(ImportError):
        voice._ensure_model()


async def test_load_runs_in_thread(monkeypatch):
    _patch_whisper_model(monkeypatch)
    voice = _make_voice()

    await voice.load()
    assert voice._model is not None


# --- STT ----------------------------------------------------------------------


async def test_transcribe_bytes_empty_returns_empty(monkeypatch):
    voice = _make_voice()

    assert await voice.transcribe_bytes(b"") == ""


async def test_transcribe_bytes_full_flow(monkeypatch):
    _patch_whisper_model(monkeypatch)
    _patch_decode_audio(monkeypatch)
    voice = _make_voice()

    text = await voice.transcribe_bytes(b"audio-webm")
    assert text == "hola mundo"


async def test_transcribe_bytes_empty_audio_returns_empty(monkeypatch):
    _patch_whisper_model(monkeypatch)
    _patch_decode_audio(monkeypatch, empty=True)
    voice = _make_voice()

    assert await voice.transcribe_bytes(b"silence") == ""


async def test_transcribe_bytes_cleans_temp_file_on_error(monkeypatch, tmp_path):
    """Si decode_audio falla, el archivo temporal se borra igual (finally)."""
    _patch_whisper_model(monkeypatch)

    def _boom(path):
        raise RuntimeError("decode falló")
    monkeypatch.setattr(faster_whisper.audio, "decode_audio", _boom)

    monkeypatch.setattr("app.server.voice.tempfile.gettempdir", lambda: str(tmp_path))
    voice = _make_voice()

    with pytest.raises(RuntimeError, match="decode falló"):
        await voice.transcribe_bytes(b"bad-audio")

    leftovers = list(tmp_path.glob("jarvis_web_stt_*.webm"))
    assert leftovers == []


async def test_transcribe_file_full_flow(monkeypatch):
    _patch_whisper_model(monkeypatch)
    _patch_decode_audio(monkeypatch)
    voice = _make_voice()

    assert await voice.transcribe_file(r"C:\tmp\audio.webm") == "hola mundo"


async def test_transcribe_file_empty_audio_returns_empty(monkeypatch):
    _patch_whisper_model(monkeypatch)
    _patch_decode_audio(monkeypatch, empty=True)
    voice = _make_voice()

    assert await voice.transcribe_file(r"C:\tmp\silence.webm") == ""


# --- TTS ----------------------------------------------------------------------


async def test_synthesize_empty_text_returns_empty(monkeypatch):
    voice = _make_voice()
    assert await voice.synthesize("   ") == b""


async def test_synthesize_streams_audio_chunks(monkeypatch):
    communicate_calls = []

    class FakeCommunicate:
        def __init__(self, text, voice, rate):
            communicate_calls.append((text, voice, rate))

        async def stream(self):
            yield {"type": "sentence", "data": b"no es audio"}
            yield {"type": "audio", "data": b"\x00\x01"}
            yield {"type": "audio", "data": b"\x02\x03"}

    monkeypatch.setattr("edge_tts.Communicate", FakeCommunicate)
    voice = _make_voice(voice="eso", rate="+5%")

    result = await voice.synthesize("hola mundo")
    assert result == b"\x00\x01\x02\x03"
    assert communicate_calls == [("hola mundo", "eso", "+5%")]


async def test_synthesize_uses_default_voice_and_rate(monkeypatch):
    calls = []

    class FakeCommunicate:
        def __init__(self, text, voice, rate):
            calls.append((text, voice, rate))

        async def stream(self):
            yield {"type": "audio", "data": b"\x01"}
            return

    monkeypatch.setattr("edge_tts.Communicate", FakeCommunicate)
    voice = _make_voice()
    result = await voice.synthesize("hola")
    assert result == b"\x01"
    assert calls[0][1] == "es-MX-JorgeNeural"
    assert calls[0][2] == "+0%"