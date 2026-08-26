from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from app.voice.stt import whisper_provider as provider_module
from app.voice.stt.whisper_provider import WhisperSTTProvider


class _FakeRecorder:
    def __init__(self, audio: np.ndarray) -> None:
        self._audio = audio
        self.record_calls = 0

    def record(self) -> np.ndarray:
        self.record_calls += 1
        return self._audio


class _FakeWhisperModel:
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        self.last_transcribe_kwargs: dict[str, Any] | None = None

    def transcribe(self, audio: np.ndarray, language: str | None = None) -> Any:
        self.last_transcribe_kwargs = {"audio": audio, "language": language}
        segments = [SimpleNamespace(text="hola "), SimpleNamespace(text="mundo")]
        return segments, SimpleNamespace(language="es")


@pytest.fixture
def patch_model(monkeypatch):
    fake_model = _FakeWhisperModel()
    monkeypatch.setattr(provider_module, "WhisperModel", lambda *a, **kw: fake_model)
    return fake_model


async def test_listen_transcribes_recorded_audio(patch_model):
    recorder = _FakeRecorder(np.array([0.1, 0.2], dtype=np.float32))
    provider = WhisperSTTProvider(recorder=recorder, model_size="tiny", language="es")

    text = await provider.listen()

    assert text == "hola mundo"
    assert recorder.record_calls == 1
    assert patch_model.last_transcribe_kwargs["language"] == "es"


async def test_listen_returns_empty_string_when_no_audio_captured(patch_model):
    recorder = _FakeRecorder(np.zeros(0, dtype=np.float32))
    provider = WhisperSTTProvider(recorder=recorder)

    text = await provider.listen()

    assert text == ""
    assert patch_model.last_transcribe_kwargs is None


async def test_transcribe_is_a_public_reusable_method(patch_model):
    # La UI gráfica (Fase 7) llama a transcribe() directamente con el audio
    # que grabó ella misma vía PushToTalkRecorder, sin pasar por listen().
    provider = WhisperSTTProvider(recorder=_FakeRecorder(np.zeros(0, dtype=np.float32)))

    text = await provider.transcribe(np.array([0.1, 0.2], dtype=np.float32))

    assert text == "hola mundo"


async def test_transcribe_returns_empty_string_for_empty_audio(patch_model):
    provider = WhisperSTTProvider(recorder=_FakeRecorder(np.zeros(0, dtype=np.float32)))

    text = await provider.transcribe(np.zeros(0, dtype=np.float32))

    assert text == ""
    assert patch_model.last_transcribe_kwargs is None


def test_recorder_is_publicly_accessible(patch_model):
    recorder = _FakeRecorder(np.zeros(0, dtype=np.float32))
    provider = WhisperSTTProvider(recorder=recorder)

    assert provider.recorder is recorder


async def test_transcribe_file_decodes_and_transcribes_an_audio_file(patch_model, monkeypatch):
    # Notas de voz de Telegram (TelegramInterface.handle_voice): un .ogg en
    # disco, no audio ya capturado del micrófono — se decodifica con PyAV
    # (faster_whisper.audio.decode_audio) en vez de pasar por el recorder.
    decoded = np.array([0.1, 0.2], dtype=np.float32)
    calls: list[str] = []

    def fake_decode_audio(path: str, sampling_rate: int = 16000) -> np.ndarray:
        calls.append(path)
        return decoded

    monkeypatch.setattr("faster_whisper.audio.decode_audio", fake_decode_audio)
    provider = WhisperSTTProvider(recorder=_FakeRecorder(np.zeros(0, dtype=np.float32)))

    text = await provider.transcribe_file("/tmp/nota_de_voz.ogg")

    assert text == "hola mundo"
    assert calls == ["/tmp/nota_de_voz.ogg"]
