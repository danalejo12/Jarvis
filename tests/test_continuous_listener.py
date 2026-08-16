from __future__ import annotations

import threading
from typing import Any

import numpy as np
import pytest

from app.voice import continuous_listener as cl_module
from app.voice.continuous_listener import ContinuousListener


class _FakeInputStream:
    def __init__(self, chunks: list[np.ndarray], **kwargs: Any) -> None:
        self._chunks = chunks
        self._callback = kwargs["callback"]

    def __enter__(self) -> "_FakeInputStream":
        for chunk in self._chunks:
            self._callback(chunk, len(chunk), None, None)
        return self

    def __exit__(self, *exc_info: Any) -> bool:
        return False


def _fake_clock(times: list[float]):
    it = iter(times)
    return lambda: next(it)


LOUD = np.array([[0.5]], dtype=np.float32)
SILENT = np.array([[0.0]], dtype=np.float32)


def test_record_utterance_stops_after_silence_and_returns_captured_audio(monkeypatch):
    listener = ContinuousListener(silence_threshold=0.02, silence_duration=0.5)
    chunks = [LOUD, LOUD, SILENT, SILENT]
    times = [0.0, 0.1, 0.2, 0.8]  # último: 0.8 - 0.2 = 0.6s de silencio >= 0.5s -> corta

    monkeypatch.setattr(cl_module.sd, "InputStream", lambda **kw: _FakeInputStream(chunks, **kw))
    monkeypatch.setattr(cl_module.time, "monotonic", _fake_clock(times))

    audio = listener.record_utterance(threading.Event())

    assert audio.shape[0] == 4
    np.testing.assert_allclose(audio, [0.5, 0.5, 0.0, 0.0])


def test_record_utterance_returns_empty_array_when_stop_event_preset(monkeypatch):
    listener = ContinuousListener()
    monkeypatch.setattr(cl_module.sd, "InputStream", lambda **kw: _FakeInputStream([], **kw))

    stop_event = threading.Event()
    stop_event.set()

    audio = listener.record_utterance(stop_event)

    assert audio.size == 0


def test_record_utterance_calls_on_speech_start_once(monkeypatch):
    listener = ContinuousListener(silence_threshold=0.02, silence_duration=0.5)
    chunks = [LOUD, LOUD, SILENT, SILENT]
    times = [0.0, 0.1, 0.2, 0.8]

    monkeypatch.setattr(cl_module.sd, "InputStream", lambda **kw: _FakeInputStream(chunks, **kw))
    monkeypatch.setattr(cl_module.time, "monotonic", _fake_clock(times))

    calls: list[None] = []
    listener.record_utterance(threading.Event(), on_speech_start=lambda: calls.append(None))

    assert len(calls) == 1


def test_record_utterance_cuts_off_at_max_utterance_seconds(monkeypatch):
    listener = ContinuousListener(silence_threshold=0.02, max_utterance_seconds=15.0)
    chunks = [LOUD, LOUD]
    times = [0.0, 20.0]  # supera max_utterance_seconds antes de que haya silencio

    monkeypatch.setattr(cl_module.sd, "InputStream", lambda **kw: _FakeInputStream(chunks, **kw))
    monkeypatch.setattr(cl_module.time, "monotonic", _fake_clock(times))

    audio = listener.record_utterance(threading.Event())

    assert audio.shape[0] == 2


def test_record_utterance_reports_rms_level_for_every_frame_including_silence(monkeypatch):
    # Fase 12 Definitiva: on_level() debe recibir el RMS de TODOS los
    # frames (voz y silencio), a diferencia de on_speech_start que solo
    # dispara una vez — pensado para animar un waveform en vivo.
    listener = ContinuousListener(silence_threshold=0.02, silence_duration=0.5)
    chunks = [LOUD, LOUD, SILENT, SILENT]
    times = [0.0, 0.1, 0.2, 0.8]

    monkeypatch.setattr(cl_module.sd, "InputStream", lambda **kw: _FakeInputStream(chunks, **kw))
    monkeypatch.setattr(cl_module.time, "monotonic", _fake_clock(times))

    levels: list[float] = []
    listener.record_utterance(threading.Event(), on_level=levels.append)

    assert len(levels) == 4
    assert levels[0] == pytest.approx(0.5, abs=1e-6)
    assert levels[-1] == pytest.approx(0.0, abs=1e-6)
