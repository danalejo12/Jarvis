from __future__ import annotations

import asyncio
import json
from typing import Any

import numpy as np
import pytest

from app.ai.context import ConversationContext
from app.ai.jarvis_core import JarvisCore
from app.automation.engine import AutomationEngine
from app.automation.models import Automation
from app.database.db import init_db
from app.interfaces.llm_provider import LLMProvider, LLMResponse, Message
from app.memory.vault import ObsidianVault
from app.ui.window import JarvisWindow


class _StubProvider(LLMProvider):
    def __init__(self, text: str = "Hola, soy JARVIS.") -> None:
        self._text = text

    async def generate(
        self, messages: list[Message], tools: list[dict[str, Any]] | None = None
    ) -> LLMResponse:
        return LLMResponse(content=self._text)


class _FailingProvider(LLMProvider):
    async def generate(
        self, messages: list[Message], tools: list[dict[str, Any]] | None = None
    ) -> LLMResponse:
        raise RuntimeError("boom")


class _FakeWindow:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def evaluate_js(self, script: str) -> Any:
        self.calls.append(script)


class _FakeTTS:
    def __init__(self) -> None:
        self.spoken: list[str] = []

    async def speak(self, text: str) -> None:
        self.spoken.append(text)


class _FakeRecorder:
    def __init__(self, audio: np.ndarray) -> None:
        self._audio = audio
        self.waited = False

    def wait_for_key_press(self) -> None:
        self.waited = True

    def record_while_held(self) -> np.ndarray:
        return self._audio


class _FakeSTTWithRecorder:
    def __init__(self, audio: np.ndarray, transcript: str) -> None:
        self.recorder = _FakeRecorder(audio)
        self._transcript = transcript

    async def transcribe(self, audio: np.ndarray) -> str:
        return self._transcript if audio.size else ""


class _FakeContinuousListener:
    """Devuelve, en orden, cada array de `utterances` en llamadas sucesivas
    a `record_utterance` — simula una secuencia de frases detectadas por el
    VAD sin tocar hardware real."""

    def __init__(self, utterances: list[np.ndarray]) -> None:
        self._utterances = list(utterances)
        self.calls = 0

    def record_utterance(self, stop_event: Any, on_speech_start: Any = None) -> np.ndarray:
        self.calls += 1
        if on_speech_start is not None:
            on_speech_start()
        if not self._utterances:
            return np.zeros(0, dtype=np.float32)
        return self._utterances.pop(0)


class _FakeSTTWithTranscripts:
    """STT falso sin recorder de push-to-talk (solo se usa desde el modo de
    escucha continua): mapea cada array de audio a su transcripción."""

    def __init__(self, mapping: dict[bytes, str]) -> None:
        self._mapping = mapping

    async def transcribe(self, audio: np.ndarray) -> str:
        return self._mapping.get(audio.tobytes(), "")


def _core(tmp_path, provider: LLMProvider | None = None) -> JarvisCore:
    db_path = tmp_path / "jarvis.db"
    init_db(db_path)
    context = ConversationContext(db_path)
    return JarvisCore(provider or _StubProvider(), context)


def _attached_window(core: JarvisCore, **kwargs: Any) -> tuple[JarvisWindow, _FakeWindow]:
    fake_window = _FakeWindow()
    window = JarvisWindow(core, push_to_talk_key="f9", **kwargs)
    window._window = fake_window
    window._loop = asyncio.get_running_loop()
    return window, fake_window


def _dispatched_events(fake_window: _FakeWindow) -> list[str]:
    return fake_window.calls


async def test_handle_text_adds_messages_and_returns_to_idle(tmp_path):
    window, fake_window = _attached_window(_core(tmp_path), stt=None, tts=None)

    await window._handle_text("Hola")

    calls = _dispatched_events(fake_window)
    assert any('"message"' in c and '"user"' in c for c in calls)
    assert any('"message"' in c and '"assistant"' in c for c in calls)
    assert any('"state"' in c and '"idle"' in c for c in calls)


async def test_handle_text_ignores_blank_input(tmp_path):
    window, fake_window = _attached_window(_core(tmp_path), stt=None, tts=None)

    await window._handle_text("   ")

    assert fake_window.calls == []


async def test_think_and_respond_speaks_when_requested(tmp_path):
    tts = _FakeTTS()
    window, _ = _attached_window(_core(tmp_path), stt=None, tts=tts)

    await window._think_and_respond("Hola", speak=True)

    assert tts.spoken == ["Hola, soy JARVIS."]


async def test_think_and_respond_does_not_speak_for_text_mode(tmp_path):
    tts = _FakeTTS()
    window, _ = _attached_window(_core(tmp_path), stt=None, tts=tts)

    await window._think_and_respond("Hola", speak=False)

    assert tts.spoken == []


async def test_think_and_respond_reports_errors_and_returns_to_idle(tmp_path):
    window, fake_window = _attached_window(_core(tmp_path, _FailingProvider()), stt=None, tts=None)

    await window._think_and_respond("Hola", speak=False)

    calls = _dispatched_events(fake_window)
    assert any('"system"' in c and "boom" in c for c in calls)
    assert calls[-1] and '"idle"' in calls[-1]


async def test_voice_loop_iteration_uses_recorder_two_phase_flow(tmp_path):
    audio = np.array([0.1, 0.2], dtype=np.float32)
    stt = _FakeSTTWithRecorder(audio, "hola desde voz")
    window, fake_window = _attached_window(_core(tmp_path), stt=stt, tts=None)

    voice_task = asyncio.ensure_future(window._voice_loop())
    try:
        await asyncio.sleep(0.05)
    finally:
        voice_task.cancel()
        try:
            await voice_task
        except asyncio.CancelledError:
            pass

    assert stt.recorder.waited is True
    calls = _dispatched_events(fake_window)
    assert any('"ready"' in c for c in calls)
    assert any('"listening"' in c for c in calls)
    assert any('"hola desde voz"' in c for c in calls)


def test_respond_confirmation_delegates_to_confirmation_provider(tmp_path):
    class _FakeConfirmation:
        def __init__(self) -> None:
            self.resolved: tuple[str, bool] | None = None

        def resolve(self, request_id: str, answer: bool) -> None:
            self.resolved = (request_id, answer)

    confirmation = _FakeConfirmation()
    window = JarvisWindow(
        _core(tmp_path), stt=None, tts=None, push_to_talk_key="f9", confirmation=confirmation
    )

    window.respond_confirmation("req-1", True)

    assert confirmation.resolved == ("req-1", True)


def test_constructing_window_with_automation_engine_wires_on_result(tmp_path):
    engine = AutomationEngine(ObsidianVault(tmp_path / "vault"), core_factory=lambda: _core(tmp_path))

    window = JarvisWindow(
        _core(tmp_path), stt=None, tts=None, push_to_talk_key="f9", automation_engine=engine
    )

    assert engine.on_result == window._handle_automation_result


async def test_handle_automation_result_pushes_message_and_speaks(tmp_path):
    tts = _FakeTTS()
    window, fake_window = _attached_window(_core(tmp_path), stt=None, tts=tts)
    automation = Automation(name="Café", trigger="daily@08:00", prompt="x")

    await window._handle_automation_result(automation, "Te recordé el café.")

    calls = _dispatched_events(fake_window)
    # _push serializa con json.dumps (ensure_ascii=True), así que los acentos
    # llegan como \uXXXX en el script — comparamos contra la misma codificación.
    assert any(
        '"automation"' in c and json.dumps(automation.name) in c and "Te record" in c
        for c in calls
    )
    assert tts.spoken == ["Te recordé el café."]


async def test_handle_automation_result_without_tts_does_not_raise(tmp_path):
    window, fake_window = _attached_window(_core(tmp_path), stt=None, tts=None)
    automation = Automation(name="Café", trigger="daily@08:00", prompt="x")

    await window._handle_automation_result(automation, "resultado")  # no debe lanzar

    assert any('"automation"' in c for c in _dispatched_events(fake_window))


# --- activación por voz ("jarvis") / botón de micrófono (escucha continua) ---


def test_toggle_listening_flips_flag_and_pushes_event(tmp_path):
    fake_window = _FakeWindow()
    window = JarvisWindow(_core(tmp_path), stt=None, tts=None, push_to_talk_key="f9")
    window._window = fake_window

    window.toggle_listening(True)
    assert window._listening_enabled is True
    assert any('"listeningMode"' in c and "true" in c for c in _dispatched_events(fake_window))

    window.toggle_listening(False)
    assert window._listening_enabled is False
    assert any('"listeningMode"' in c and "false" in c for c in _dispatched_events(fake_window))


def test_toggle_listening_without_argument_flips_current_state(tmp_path):
    window = JarvisWindow(_core(tmp_path), stt=None, tts=None, push_to_talk_key="f9")

    window.toggle_listening()
    assert window._listening_enabled is True

    window.toggle_listening()
    assert window._listening_enabled is False


async def test_wake_word_loop_does_nothing_while_listening_disabled(tmp_path):
    audio = np.array([0.1], dtype=np.float32)
    listener = _FakeContinuousListener([audio])
    stt = _FakeSTTWithTranscripts({})
    window, _ = _attached_window(
        _core(tmp_path), stt=stt, tts=None, continuous_listener=listener, wake_word="jarvis"
    )
    # No se llama a toggle_listening(True): la escucha sigue apagada.

    task = asyncio.ensure_future(window._wake_word_loop())
    try:
        await asyncio.sleep(0.05)
    finally:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    assert listener.calls == 0


async def test_wake_word_loop_ignores_utterances_without_the_wake_word(tmp_path):
    audio = np.array([0.3], dtype=np.float32)
    listener = _FakeContinuousListener([audio])
    stt = _FakeSTTWithTranscripts({audio.tobytes(): "el clima esta lindo hoy"})
    window, fake_window = _attached_window(
        _core(tmp_path), stt=stt, tts=None, continuous_listener=listener, wake_word="jarvis"
    )
    window.toggle_listening(True)

    task = asyncio.ensure_future(window._wake_word_loop())
    try:
        await asyncio.sleep(0.05)
    finally:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    assert not any('"user"' in c for c in _dispatched_events(fake_window))


async def test_wake_word_loop_handles_wake_word_with_command_in_one_utterance(tmp_path):
    audio = np.array([0.1], dtype=np.float32)
    listener = _FakeContinuousListener([audio])
    stt = _FakeSTTWithTranscripts({audio.tobytes(): "jarvis dime la hora"})
    window, fake_window = _attached_window(
        _core(tmp_path), stt=stt, tts=None, continuous_listener=listener, wake_word="jarvis"
    )
    window.toggle_listening(True)

    task = asyncio.ensure_future(window._wake_word_loop())
    try:
        await asyncio.sleep(0.05)
    finally:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    calls = _dispatched_events(fake_window)
    assert listener.calls >= 1
    assert any('"user"' in c and "dime la hora" in c for c in calls)
    assert any('"assistant"' in c for c in calls)


async def test_wake_word_loop_greets_and_listens_again_when_wake_word_said_alone(tmp_path):
    audio_wake = np.array([0.1], dtype=np.float32)
    audio_command = np.array([0.2], dtype=np.float32)
    listener = _FakeContinuousListener([audio_wake, audio_command])
    stt = _FakeSTTWithTranscripts(
        {audio_wake.tobytes(): "jarvis", audio_command.tobytes(): "dime la hora"}
    )
    tts = _FakeTTS()
    window, fake_window = _attached_window(
        _core(tmp_path), stt=stt, tts=tts, continuous_listener=listener, wake_word="jarvis"
    )
    window.toggle_listening(True)

    task = asyncio.ensure_future(window._wake_word_loop())
    try:
        await asyncio.sleep(0.05)
    finally:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    assert listener.calls >= 2
    assert tts.spoken == ["Hola, te escucho.", "Hola, soy JARVIS."]
    calls = _dispatched_events(fake_window)
    assert any('"user"' in c and "dime la hora" in c for c in calls)
