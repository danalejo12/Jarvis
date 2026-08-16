from __future__ import annotations

from typing import Any

import numpy as np
import pytest

from app.voice import push_to_talk as ptt_module
from app.voice.push_to_talk import PushToTalkRecorder


def test_parse_key_resolves_named_key():
    recorder = PushToTalkRecorder(hotkey="f9")
    assert recorder._hotkey == ptt_module.keyboard.Key.f9


def test_parse_key_resolves_single_character():
    recorder = PushToTalkRecorder(hotkey="j")
    assert recorder._hotkey == ptt_module.keyboard.KeyCode.from_char("j")


def test_parse_key_raises_for_unknown_multi_char_key():
    with pytest.raises(ValueError):
        PushToTalkRecorder(hotkey="noexiste")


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


def _fake_listener_factory(target_key: Any) -> type:
    class _FakeListener:
        def __init__(self, on_press: Any = None, on_release: Any = None) -> None:
            self._on_press = on_press
            self._on_release = on_release

        def __enter__(self) -> "_FakeListener":
            if self._on_press is not None:
                self._on_press(target_key)
            if self._on_release is not None:
                self._on_release(target_key)
            return self

        def __exit__(self, *exc_info: Any) -> bool:
            return False

        def join(self) -> None:
            pass

    return _FakeListener


def test_record_captures_audio_between_press_and_release(monkeypatch):
    chunk = np.array([[0.1], [0.2]], dtype=np.float32)
    recorder = PushToTalkRecorder(hotkey="f9")

    monkeypatch.setattr(ptt_module.sd, "InputStream", lambda **kw: _FakeInputStream([chunk], **kw))
    monkeypatch.setattr(
        ptt_module.keyboard, "Listener", _fake_listener_factory(ptt_module.keyboard.Key.f9)
    )

    audio = recorder.record()

    np.testing.assert_allclose(audio, [0.1, 0.2])


def test_record_returns_empty_array_when_no_audio_captured(monkeypatch):
    recorder = PushToTalkRecorder(hotkey="f9")

    monkeypatch.setattr(ptt_module.sd, "InputStream", lambda **kw: _FakeInputStream([], **kw))
    monkeypatch.setattr(
        ptt_module.keyboard, "Listener", _fake_listener_factory(ptt_module.keyboard.Key.f9)
    )

    audio = recorder.record()

    assert audio.size == 0


def test_wait_for_key_press_and_record_while_held_are_independently_callable(monkeypatch):
    # La UI gráfica (Fase 7) pilotea estas dos fases por separado para poder
    # mostrar "esperando la tecla" y "grabando" como estados distintos.
    chunk = np.array([[0.5]], dtype=np.float32)
    recorder = PushToTalkRecorder(hotkey="f9")

    monkeypatch.setattr(ptt_module.sd, "InputStream", lambda **kw: _FakeInputStream([chunk], **kw))
    monkeypatch.setattr(
        ptt_module.keyboard, "Listener", _fake_listener_factory(ptt_module.keyboard.Key.f9)
    )

    recorder.wait_for_key_press()  # no debe lanzar ni bloquear con el fake listener
    audio = recorder.record_while_held()

    np.testing.assert_allclose(audio, [0.5])


def test_record_while_held_reports_rms_level_per_frame(monkeypatch):
    # Fase 12 Definitiva: on_level() debe recibir el RMS real de cada frame,
    # para que la UI anime un waveform en vivo mientras se graba.
    chunk = np.full((4, 1), 0.1, dtype=np.float32)
    recorder = PushToTalkRecorder(hotkey="f9")

    monkeypatch.setattr(ptt_module.sd, "InputStream", lambda **kw: _FakeInputStream([chunk], **kw))
    monkeypatch.setattr(
        ptt_module.keyboard, "Listener", _fake_listener_factory(ptt_module.keyboard.Key.f9)
    )

    levels: list[float] = []
    recorder.record_while_held(on_level=levels.append)

    assert len(levels) == 1
    assert levels[0] == pytest.approx(0.1, abs=1e-6)
