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
from app.interfaces.tool import RiskLevel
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

    async def speak(self, text: str, on_word: Any = None) -> None:
        self.spoken.append(text)


class _FakeRecorder:
    def __init__(self, audio: np.ndarray) -> None:
        self._audio = audio
        self.waited = False

    def wait_for_key_press(self) -> None:
        self.waited = True

    def record_while_held(self, on_level: Any = None) -> np.ndarray:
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

    def record_utterance(self, stop_event: Any, on_speech_start: Any = None, on_level: Any = None) -> np.ndarray:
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


async def test_think_and_respond_reports_errors_and_sets_error_state(tmp_path):
    window, fake_window = _attached_window(_core(tmp_path, _FailingProvider()), stt=None, tts=None)

    await window._think_and_respond("Hola", speak=False)

    calls = _dispatched_events(fake_window)
    assert any('"system"' in c and "boom" in c for c in calls)
    assert calls[-1] and '"error"' in calls[-1] and "boom" in calls[-1]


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


class _FakeTask:
    def __init__(self) -> None:
        self.cancelled = False

    def cancel(self) -> None:
        self.cancelled = True


class _FakeLoop:
    """Loop falso que ejecuta call_soon_threadsafe de inmediato en vez de
    encolarlo — evita tocar el loop real de asyncio que pytest-asyncio usa
    para correr este mismo test (llamar loop.stop() ahí rompería el runner)."""

    def __init__(self) -> None:
        self.stopped = False

    def call_soon_threadsafe(self, callback: Any, *args: Any) -> None:
        callback(*args)

    def stop(self) -> None:
        self.stopped = True


def test_shutdown_cancels_every_tracked_background_task_and_stops_the_loop(tmp_path):
    window = JarvisWindow(_core(tmp_path), stt=None, tts=None, push_to_talk_key="f9")
    fake_loop = _FakeLoop()
    window._loop = fake_loop
    tasks = [_FakeTask(), _FakeTask(), _FakeTask()]
    window._background_tasks = tasks

    window.shutdown()

    assert all(task.cancelled for task in tasks)
    assert fake_loop.stopped is True


def test_shutdown_without_a_loop_does_not_raise(tmp_path):
    window = JarvisWindow(_core(tmp_path), stt=None, tts=None, push_to_talk_key="f9")

    window.shutdown()  # nunca se llamó a run(): _loop sigue en None


class _FakeTray:
    def __init__(self) -> None:
        self.stopped = False

    def stop(self) -> None:
        self.stopped = True


class _FakeHotkeys:
    def __init__(self) -> None:
        self.stopped = False

    def stop(self) -> None:
        self.stopped = True


class _FakeWebviewWindow(_FakeWindow):
    def __init__(self) -> None:
        super().__init__()
        self.hidden = False
        self.shown = False
        self.destroyed = False

    def hide(self) -> None:
        self.hidden = True

    def show(self) -> None:
        self.shown = True

    def destroy(self) -> None:
        self.destroyed = True


def test_shutdown_also_stops_tray_and_hotkeys(tmp_path):
    window = JarvisWindow(_core(tmp_path), stt=None, tts=None, push_to_talk_key="f9")
    tray, hotkeys = _FakeTray(), _FakeHotkeys()
    window._tray = tray
    window._hotkeys = hotkeys

    window.shutdown()

    assert tray.stopped is True
    assert hotkeys.stopped is True


def test_on_window_closing_hides_instead_of_destroying_when_minimize_to_tray_enabled(tmp_path):
    window = JarvisWindow(
        _core(tmp_path), stt=None, tts=None, push_to_talk_key="f9", minimize_to_tray=True
    )
    fake = _FakeWebviewWindow()
    window._window = fake

    result = window._on_window_closing()

    assert result is False  # cancela el cierre real
    assert fake.hidden is True
    assert fake.destroyed is False


def test_on_window_closing_shuts_down_when_minimize_to_tray_disabled(tmp_path):
    window = JarvisWindow(
        _core(tmp_path), stt=None, tts=None, push_to_talk_key="f9", minimize_to_tray=False
    )
    fake = _FakeWebviewWindow()
    window._window = fake
    tray = _FakeTray()
    window._tray = tray

    result = window._on_window_closing()

    assert result is None  # deja pasar el cierre normal
    assert fake.hidden is False
    assert tray.stopped is True  # shutdown() se llamó de verdad


def test_show_from_tray_shows_the_window(tmp_path):
    window = JarvisWindow(_core(tmp_path), stt=None, tts=None, push_to_talk_key="f9")
    fake = _FakeWebviewWindow()
    window._window = fake

    window._show_from_tray()

    assert fake.shown is True


def test_show_panel_from_tray_shows_window_and_pushes_panel_event(tmp_path):
    window = JarvisWindow(_core(tmp_path), stt=None, tts=None, push_to_talk_key="f9")
    fake = _FakeWebviewWindow()
    window._window = fake

    window._show_panel_from_tray("config")

    assert fake.shown is True
    assert any('"showPanel"' in c and '"config"' in c for c in fake.calls)


def test_exit_from_tray_shuts_down_and_destroys_the_window(tmp_path):
    window = JarvisWindow(_core(tmp_path), stt=None, tts=None, push_to_talk_key="f9")
    fake = _FakeWebviewWindow()
    window._window = fake
    tray = _FakeTray()
    window._tray = tray

    window._exit_from_tray()

    assert tray.stopped is True
    assert fake.destroyed is True


async def test_trigger_hotkey_enables_continuous_listening(tmp_path):
    window, fake_window = _attached_window(_core(tmp_path), stt=None, tts=None)

    window._trigger_hotkey()
    await asyncio.sleep(0)

    assert window._listening_enabled is True
    assert any('"listeningMode"' in c and "true" in c for c in _dispatched_events(fake_window))


async def test_toggle_listening_from_tray_flips_current_state(tmp_path):
    window, _ = _attached_window(_core(tmp_path), stt=None, tts=None)

    window._toggle_listening_from_tray()
    await asyncio.sleep(0)

    assert window._listening_enabled is True


# --- paneles informativos (Fase 12 Definitiva) ------------------------------


class _EchoTool:
    name = "echo"
    description = "Devuelve el texto recibido"
    risk_level = RiskLevel.SAFE

    async def execute(self, **kwargs: Any) -> Any:
        return None


async def test_get_system_status_reflects_real_wiring(tmp_path):
    window, _ = _attached_window(
        _core(tmp_path), stt=_FakeSTTWithRecorder(np.zeros(0, dtype=np.float32), ""), tts=_FakeTTS()
    )
    # sin herramientas ni vault: refleja "no disponible" en vez de inventar
    filas = {f["label"]: f for f in window.get_system_status()}

    assert filas["Voz"]["ok"] is True
    assert filas["Visión"]["ok"] is False  # "analizar_pantalla" no está entre las tools de este core
    assert filas["Memoria"]["ok"] is False  # no se pasó vault
    assert filas["Seguridad"]["ok"] is False  # no se pasó permission_manager


def test_get_tools_lists_registered_tools(tmp_path):
    core = JarvisCore(_StubProvider(), _make_context(tmp_path), tools={"echo": _EchoTool()})
    window, _ = _attached_window_with_core(core)

    tools = window.get_tools()

    assert tools == [{"name": "echo", "description": "Devuelve el texto recibido", "risk": "SAFE"}]


def _make_context(tmp_path) -> ConversationContext:
    db_path = tmp_path / "jarvis.db"
    init_db(db_path)
    return ConversationContext(db_path)


def _attached_window_with_core(core: JarvisCore, **kwargs: Any) -> tuple[JarvisWindow, _FakeWindow]:
    fake_window = _FakeWindow()
    kwargs.setdefault("stt", None)
    kwargs.setdefault("tts", None)
    window = JarvisWindow(core, push_to_talk_key="f9", **kwargs)
    window._window = fake_window
    return window, fake_window


def test_get_provider_status_returns_empty_without_settings(tmp_path):
    window, _ = _attached_window_with_core(_core(tmp_path))

    assert window.get_provider_status() == []


def test_get_agents_lists_the_static_agent_registry(tmp_path):
    window, _ = _attached_window_with_core(_core(tmp_path))

    agents = window.get_agents()

    assert {a["id"] for a in agents} == {"coding", "research", "files", "system"}
    assert all(a["name"] and a["description"] for a in agents)


def test_get_memory_summary_returns_empty_without_vault(tmp_path):
    window, _ = _attached_window_with_core(_core(tmp_path))

    assert window.get_memory_summary() == {}


def test_get_automations_returns_empty_without_vault(tmp_path):
    window, _ = _attached_window_with_core(_core(tmp_path))

    assert window.get_automations() == []


async def test_toggle_automation_without_the_tool_reports_unavailable(tmp_path):
    window, fake_window = _attached_window(_core(tmp_path), stt=None, tts=None)

    resultado = await window.toggle_automation("Café", True)

    assert "no está disponible" in resultado


# --- autostart (Fase 12 Definitiva) -----------------------------------------


def test_enable_autostart_calls_winreg_helper_with_the_resolved_exe_path(tmp_path, monkeypatch):
    import app.ui.window as window_module

    calls: list[str] = []
    monkeypatch.setattr(window_module, "enable_autostart", lambda exe_path: calls.append(exe_path))
    window, _ = _attached_window_with_core(_core(tmp_path))

    window.enable_autostart()

    assert len(calls) == 1
    assert "main.py" in calls[0]  # en modo dev (no frozen), apunta al script


def test_disable_autostart_delegates_to_winreg_helper(tmp_path, monkeypatch):
    import app.ui.window as window_module

    calls: list[None] = []
    monkeypatch.setattr(window_module, "disable_autostart", lambda: calls.append(None))
    window, _ = _attached_window_with_core(_core(tmp_path))

    window.disable_autostart()

    assert len(calls) == 1


def test_is_autostart_enabled_delegates_to_winreg_helper(tmp_path, monkeypatch):
    import app.ui.window as window_module

    monkeypatch.setattr(window_module, "is_autostart_enabled", lambda: True)
    window, _ = _attached_window_with_core(_core(tmp_path))

    assert window.is_autostart_enabled() is True


def test_autostart_exe_path_uses_sys_executable_when_frozen(tmp_path, monkeypatch):
    import app.ui.window as window_module

    monkeypatch.setattr(window_module.sys, "frozen", True, raising=False)
    monkeypatch.setattr(window_module.sys, "executable", r"C:\JARVIS\JARVIS.exe")

    assert window_module.JarvisWindow._autostart_exe_path() == r"C:\JARVIS\JARVIS.exe"


def _settings_with_log_dir(tmp_path):
    from app.core.config import Settings

    return Settings(
        llm_provider="google", model="m", google_api_key="", groq_api_key="",
        openrouter_api_key="", anthropic_api_key="", nvidia_api_key="",
        nvidia_model="m", nvidia_base_url="u", ollama_enabled=False,
        ollama_model="m", ollama_base_url="u", ai_cost_mode="free_only",
        obsidian_vault_path=tmp_path, workspace_path=tmp_path, documents_allowed_paths=(),
        stt_provider="local", tts_provider="local", tts_voice="v", wake_word="jarvis",
        push_to_talk_key="f9", stt_model="base", stt_language="es",
        confirm_medium_risk=True, enable_blocked_tools=False,
        automation_check_interval_seconds=30, timezone="UTC", automation_run_on_first_check=False,
        debug=False, database_path=tmp_path / "db.sqlite", log_dir=tmp_path / "logs", log_level="INFO",
        minimize_to_tray=True, global_hotkey="<ctrl>+<alt>+j",
    )


def test_ui_state_is_empty_without_settings(tmp_path):
    window, _ = _attached_window_with_core(_core(tmp_path))

    assert window._ui_state() == {}


def test_mark_autostart_prompted_persists_across_calls(tmp_path):
    settings = _settings_with_log_dir(tmp_path)
    window, _ = _attached_window_with_core(_core(tmp_path), settings=settings)

    assert window._ui_state().get("autostart_prompted", False) is False

    window.mark_autostart_prompted()

    assert window._ui_state()["autostart_prompted"] is True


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


def test_constructing_window_wires_core_on_tool_start(tmp_path):
    core = _core(tmp_path)
    window = JarvisWindow(core, stt=None, tts=None, push_to_talk_key="f9")

    assert core.on_tool_start == window._handle_tool_start


async def test_handle_tool_start_pushes_executing_state_with_tool_name(tmp_path):
    window, fake_window = _attached_window(_core(tmp_path), stt=None, tts=None)

    await window._handle_tool_start("leer_archivo", {"ruta": "x.txt"})

    calls = _dispatched_events(fake_window)
    assert any('"executing"' in c and '"leer_archivo"' in c for c in calls)


async def test_handle_tool_start_pushes_vision_state_for_analizar_pantalla(tmp_path):
    window, fake_window = _attached_window(_core(tmp_path), stt=None, tts=None)

    await window._handle_tool_start("analizar_pantalla", {})

    calls = _dispatched_events(fake_window)
    assert any('"vision"' in c for c in calls)
    assert not any('"executing"' in c for c in calls)


async def test_on_mic_level_pushes_mic_level_event(tmp_path):
    window, fake_window = _attached_window(_core(tmp_path), stt=None, tts=None)
    window._last_level_push = 0.0  # fuerza que no se descarte por el throttle

    window._on_mic_level(0.1)
    await asyncio.sleep(0)  # deja correr el call_soon_threadsafe encolado

    calls = _dispatched_events(fake_window)
    assert any('"micLevel"' in c and '"rms"' in c for c in calls)


async def test_on_tts_word_pushes_tts_word_event(tmp_path):
    window, fake_window = _attached_window(_core(tmp_path), stt=None, tts=None)

    window._on_tts_word("Hola")
    await asyncio.sleep(0)

    calls = _dispatched_events(fake_window)
    assert any('"ttsWord"' in c and '"Hola"' in c for c in calls)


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
