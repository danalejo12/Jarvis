from __future__ import annotations

import asyncio
import json
from typing import Any

import numpy as np
import pytest

from app.agent.runtime import AgentRuntime
from app.ai.context import ConversationContext
from app.ai.jarvis_core import JarvisCore
from app.application.controller import ApplicationController
from app.application.events import Event, EventBus
from app.application.state import JarvisState, JarvisStatus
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


class _SlowProvider(LLMProvider):
    """Simula un turno de LLM real que tarda — para probar cancelación real
    de una Task en curso, no una cancelación fingida."""

    def __init__(self, seconds: float) -> None:
        self._seconds = seconds

    async def generate(
        self, messages: list[Message], tools: list[dict[str, Any]] | None = None
    ) -> LLMResponse:
        await asyncio.sleep(self._seconds)
        return LLMResponse(content="no debería llegar acá")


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


def _controller_for(core: JarvisCore, *, tts: Any = None, confirmation: Any = None) -> ApplicationController:
    speak = tts.speak if tts is not None else None
    return ApplicationController(core, confirmation=confirmation, speak=speak)


def _attached_window(core: JarvisCore, **kwargs: Any) -> tuple[JarvisWindow, _FakeWindow]:
    fake_window = _FakeWindow()
    tts = kwargs.get("tts")
    confirmation = kwargs.get("confirmation")
    controller = _controller_for(core, tts=tts, confirmation=confirmation)
    window = JarvisWindow(controller, push_to_talk_key="f9", **kwargs)
    window._window = fake_window
    window._loop = asyncio.get_running_loop()
    return window, fake_window


def _attached_window_with_core(core: JarvisCore, **kwargs: Any) -> tuple[JarvisWindow, _FakeWindow]:
    fake_window = _FakeWindow()
    kwargs.setdefault("stt", None)
    kwargs.setdefault("tts", None)
    tts = kwargs.get("tts")
    confirmation = kwargs.get("confirmation")
    controller = _controller_for(core, tts=tts, confirmation=confirmation)
    window = JarvisWindow(controller, push_to_talk_key="f9", **kwargs)
    window._window = fake_window
    return window, fake_window


def _attached_window_with_agent(
    core: JarvisCore, runtime: AgentRuntime, bus: EventBus, **kwargs: Any
) -> tuple[JarvisWindow, _FakeWindow]:
    """Igual que `_attached_window`, pero comparte un único `EventBus` entre
    `ApplicationController` y `AgentRuntime` — mismo patrón que
    `main.py::_run_gui` — así los eventos `task.*` reales le llegan a la
    ventana."""
    fake_window = _FakeWindow()
    tts = kwargs.pop("tts", None)
    confirmation = kwargs.pop("confirmation", None)
    speak = tts.speak if tts is not None else None
    controller = ApplicationController(core, event_bus=bus, confirmation=confirmation, speak=speak)
    window = JarvisWindow(
        controller,
        stt=kwargs.pop("stt", None),
        tts=tts,
        push_to_talk_key="f9",
        agent_runtime=runtime,
        **kwargs,
    )
    window._window = fake_window
    window._loop = asyncio.get_running_loop()
    return window, fake_window


def _dispatched_events(fake_window: _FakeWindow) -> list[str]:
    return fake_window.calls


def _make_context(tmp_path) -> ConversationContext:
    db_path = tmp_path / "jarvis.db"
    init_db(db_path)
    return ConversationContext(db_path)


class _EchoTool:
    name = "echo"
    description = "Devuelve el texto recibido"
    risk_level = RiskLevel.SAFE

    async def execute(self, **kwargs: Any) -> Any:
        return None


# --- entrada de texto: JarvisWindow delega a ApplicationController.send_message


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


async def test_handle_text_never_speaks(tmp_path):
    tts = _FakeTTS()
    window, _ = _attached_window(_core(tmp_path), stt=None, tts=tts)

    await window._handle_text("Hola")

    assert tts.spoken == []


async def test_handle_text_reports_provider_errors_via_system_message_and_error_state(tmp_path):
    window, fake_window = _attached_window(_core(tmp_path, _FailingProvider()), stt=None, tts=None)

    await window._handle_text("Hola")  # no debe propagar la excepción

    calls = _dispatched_events(fake_window)
    assert any('"system"' in c and "boom" in c for c in calls)
    assert any('"error"' in c and "boom" in c for c in calls)


# --- traducción de eventos del EventBus -> pushes de JS ---------------------


def test_on_state_changed_pushes_executing_state_with_tool_name(tmp_path):
    window, fake_window = _attached_window_with_core(_core(tmp_path))
    status = JarvisStatus(JarvisState.EXECUTING_TOOL, {"tool": "leer_archivo"})

    window._on_state_changed(Event("state.changed", {"status": status}))

    calls = _dispatched_events(fake_window)
    assert any('"executing"' in c and '"leer_archivo"' in c for c in calls)


def test_on_state_changed_pushes_vision_state(tmp_path):
    window, fake_window = _attached_window_with_core(_core(tmp_path))
    status = JarvisStatus(JarvisState.VISION, {"tool": "analizar_pantalla"})

    window._on_state_changed(Event("state.changed", {"status": status}))

    calls = _dispatched_events(fake_window)
    assert any('"vision"' in c for c in calls)
    assert not any('"executing"' in c for c in calls)


def test_on_state_changed_pushes_error_detail(tmp_path):
    window, fake_window = _attached_window_with_core(_core(tmp_path))
    status = JarvisStatus(JarvisState.ERROR, {"error": "boom"})

    window._on_state_changed(Event("state.changed", {"status": status}))

    calls = _dispatched_events(fake_window)
    assert any('"error"' in c and "boom" in c for c in calls)


def test_on_speaking_word_pushes_tts_word_event(tmp_path):
    window, fake_window = _attached_window_with_core(_core(tmp_path))

    window._on_speaking_word(Event("speaking.word", {"word": "Hola"}))

    calls = _dispatched_events(fake_window)
    assert any('"ttsWord"' in c and '"Hola"' in c for c in calls)


async def test_on_mic_level_pushes_mic_level_event(tmp_path):
    window, fake_window = _attached_window(_core(tmp_path), stt=None, tts=None)
    window._last_level_push = 0.0  # fuerza que no se descarte por el throttle

    window._on_mic_level(0.1)
    await asyncio.sleep(0)  # deja correr el call_soon_threadsafe encolado

    calls = _dispatched_events(fake_window)
    assert any('"micLevel"' in c and '"rms"' in c for c in calls)


def test_constructing_window_wires_controller_hooks(tmp_path):
    controller = ApplicationController(_core(tmp_path))
    window = JarvisWindow(controller, stt=None, tts=None, push_to_talk_key="f9")

    assert controller.on_toggle_listening_mode == window.toggle_listening
    assert controller.on_open_window == window._activate_window
    assert controller.on_show_window == window._activate_window
    assert controller.on_hide_window == window._hide_window
    assert controller.on_toggle_window == window._toggle_window
    assert controller.on_focus_window == window._activate_window
    assert controller.on_new_chat == window._on_new_chat
    assert controller.on_start_task == window.start_task
    assert controller.on_cancel_task == window.cancel_current_task
    assert controller.on_get_current_task == window.get_current_task
    assert controller.on_restart == window.restart


async def test_end_to_end_tool_execution_pushes_executing_state_via_controller(tmp_path):
    # Integración real: JarvisCore -> ApplicationController -> EventBus ->
    # JarvisWindow, sin publicar el evento a mano — confirma que el cableado
    # completo (no solo cada pieza por separado) funciona.
    from app.interfaces.llm_provider import ToolCall
    from app.interfaces.tool import RiskLevel as RL
    from app.interfaces.tool import Tool, ToolResult

    class _SlowEchoTool(Tool):
        name = "echo"
        description = "d"
        risk_level = RL.SAFE
        input_schema = {"type": "object", "properties": {}}

        async def execute(self, **kwargs: Any) -> ToolResult:
            return ToolResult(success=True, output="ok")

    class _ToolCallingProvider(LLMProvider):
        def __init__(self) -> None:
            self._calls = 0

        async def generate(self, messages, tools=None) -> LLMResponse:
            self._calls += 1
            if self._calls == 1:
                return LLMResponse(content="", tool_calls=[ToolCall(id="c1", name="echo", input={})])
            return LLMResponse(content="listo")

    base = _core(tmp_path)
    core = JarvisCore(_ToolCallingProvider(), base._context, tools={"echo": _SlowEchoTool()})
    fake_window = _FakeWindow()
    controller = ApplicationController(core)
    window = JarvisWindow(controller, stt=None, tts=None, push_to_talk_key="f9")
    window._window = fake_window
    window._loop = asyncio.get_running_loop()

    await window._handle_text("usa echo")

    calls = _dispatched_events(fake_window)
    assert any('"executing"' in c and '"echo"' in c for c in calls)
    assert any('"assistant"' in c and '"listo"' in c for c in calls)


# --- ciclo de voz (push-to-talk) --------------------------------------------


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
    assert any('"listening"' in c for c in calls)
    assert any('"hola desde voz"' in c for c in calls)


# --- shutdown / bandeja / hotkey --------------------------------------------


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
        self.tasks_created: list[Any] = []

    def call_soon_threadsafe(self, callback: Any, *args: Any) -> None:
        callback(*args)

    def create_task(self, coro: Any) -> None:
        # Consumir la corrutina sin ejecutarla de verdad evita un warning de
        # "coroutine was never awaited" — no hace falta correrla para probar
        # la cancelación de tareas, que es lo que este fake existe a validar.
        coro.close()
        self.tasks_created.append(coro)

    def stop(self) -> None:
        self.stopped = True


def test_shutdown_cancels_every_tracked_background_task_and_stops_the_loop(tmp_path):
    window, _ = _attached_window_with_core(_core(tmp_path))
    fake_loop = _FakeLoop()
    window._loop = fake_loop
    tasks = [_FakeTask(), _FakeTask(), _FakeTask()]
    window._background_tasks = tasks

    window.shutdown()

    assert all(task.cancelled for task in tasks)
    assert fake_loop.stopped is True


def test_shutdown_without_a_loop_does_not_raise(tmp_path):
    window, _ = _attached_window_with_core(_core(tmp_path))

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
        self.restored = False
        self.destroyed = False

    def hide(self) -> None:
        self.hidden = True
        self.shown = False

    def show(self) -> None:
        self.shown = True
        self.hidden = False

    def restore(self) -> None:
        self.restored = True

    def destroy(self) -> None:
        self.destroyed = True


def test_shutdown_also_stops_tray_and_hotkeys(tmp_path):
    window, _ = _attached_window_with_core(_core(tmp_path))
    tray, hotkeys = _FakeTray(), _FakeHotkeys()
    window._tray = tray
    window._hotkeys = hotkeys

    window.shutdown()

    assert tray.stopped is True
    assert hotkeys.stopped is True


def test_on_window_closing_hides_instead_of_destroying_when_minimize_to_tray_enabled(tmp_path):
    window, _ = _attached_window_with_core(_core(tmp_path), minimize_to_tray=True)
    fake = _FakeWebviewWindow()
    window._window = fake

    result = window._on_window_closing()

    assert result is False  # cancela el cierre real
    assert fake.hidden is True
    assert fake.destroyed is False


def test_on_window_closing_shuts_down_when_minimize_to_tray_disabled(tmp_path):
    window, _ = _attached_window_with_core(_core(tmp_path), minimize_to_tray=False)
    fake = _FakeWebviewWindow()
    window._window = fake
    tray = _FakeTray()
    window._tray = tray

    result = window._on_window_closing()

    assert result is None  # deja pasar el cierre normal
    assert fake.hidden is False
    assert tray.stopped is True  # shutdown() se llamó de verdad


# --- Fase G: arranque diferido hasta que WebView2 cargó de verdad --------


def test_on_window_loaded_pushes_the_ready_payload(tmp_path):
    window, fake_window = _attached_window_with_core(
        _core(tmp_path), wake_word="jarvis", global_hotkey="<ctrl>+<alt>+j"
    )
    window._window = fake_window

    window._on_window_loaded()

    calls = _dispatched_events(fake_window)
    assert any('"ready"' in c and '"globalHotkey"' in c and "jarvis" in c for c in calls)


def test_on_window_loaded_prompts_autostart_when_not_yet_prompted(tmp_path):
    settings = _settings_with_log_dir(tmp_path)
    window, fake_window = _attached_window_with_core(_core(tmp_path), settings=settings)
    window._window = fake_window

    window._on_window_loaded()

    assert any('"promptAutostart"' in c for c in _dispatched_events(fake_window))


def test_on_window_loaded_skips_autostart_prompt_when_already_prompted(tmp_path):
    settings = _settings_with_log_dir(tmp_path)
    window, fake_window = _attached_window_with_core(_core(tmp_path), settings=settings)
    window._window = fake_window
    window.mark_autostart_prompted()
    fake_window.calls.clear()

    window._on_window_loaded()

    assert not any('"promptAutostart"' in c for c in _dispatched_events(fake_window))


def test_on_window_loaded_shows_the_window_by_default(tmp_path):
    window, _ = _attached_window_with_core(_core(tmp_path))
    fake = _FakeWebviewWindow()
    window._window = fake

    window._on_window_loaded()

    assert fake.shown is True
    assert window._window_visible is True


def test_on_window_loaded_stays_hidden_when_start_hidden(tmp_path):
    window, _ = _attached_window_with_core(_core(tmp_path), start_hidden=True)
    fake = _FakeWebviewWindow()
    window._window = fake

    window._on_window_loaded()

    assert fake.shown is False
    assert window._window_visible is False


def test_activate_window_restores_and_shows_the_window(tmp_path):
    window, _ = _attached_window_with_core(_core(tmp_path))
    fake = _FakeWebviewWindow()
    window._window = fake

    window._activate_window()

    assert fake.restored is True  # des-minimiza — show() solo no alcanza
    assert fake.shown is True
    assert window._window_visible is True


def test_hide_window_hides_and_updates_visibility_flag(tmp_path):
    window, _ = _attached_window_with_core(_core(tmp_path))
    fake = _FakeWebviewWindow()
    window._window = fake

    window._hide_window()

    assert fake.hidden is True
    assert window._window_visible is False


def test_toggle_window_hides_when_visible(tmp_path):
    window, _ = _attached_window_with_core(_core(tmp_path))
    fake = _FakeWebviewWindow()
    window._window = fake
    window._window_visible = True

    window._toggle_window()

    assert fake.hidden is True
    assert window._window_visible is False


def test_toggle_window_activates_when_hidden(tmp_path):
    window, _ = _attached_window_with_core(_core(tmp_path))
    fake = _FakeWebviewWindow()
    window._window = fake
    window._window_visible = False

    window._toggle_window()

    assert fake.shown is True
    assert window._window_visible is True


def test_show_panel_from_tray_activates_window_and_pushes_panel_event(tmp_path):
    window, _ = _attached_window_with_core(_core(tmp_path))
    fake = _FakeWebviewWindow()
    window._window = fake

    window._show_panel_from_tray("config")

    assert fake.shown is True
    assert any('"showPanel"' in c and '"config"' in c for c in fake.calls)


def test_start_agent_task_from_tray_activates_window_and_pushes_agent_composer_signal(tmp_path):
    window, _ = _attached_window_with_core(_core(tmp_path))
    fake = _FakeWebviewWindow()
    window._window = fake

    window._start_agent_task_from_tray()

    assert fake.shown is True
    assert any('"showPanel"' in c and '"chat"' in c for c in fake.calls)
    assert any('"activateAgentComposer"' in c for c in fake.calls)


def test_exit_from_tray_shuts_down_and_destroys_the_window(tmp_path):
    window, _ = _attached_window_with_core(_core(tmp_path))
    fake = _FakeWebviewWindow()
    window._window = fake
    tray = _FakeTray()
    window._tray = tray

    window._exit_from_tray()

    assert tray.stopped is True
    assert fake.destroyed is True


# --- Sprint de Reliability: HIDE != EXIT ---------------------------------
# Bug real reproducido en vivo contra una ventana pywebview real: `Salir`
# de la bandeja llama a `window.destroy()`, que en el backend real (WinForms)
# dispara `.Close()` -> el mismo evento nativo `closing` que intercepta un
# click en la X. Antes del fix, `_on_window_closing` cancelaba SIEMPRE ese
# cierre cuando `minimize_to_tray=True` (la config real por defecto),
# dejando `webview.start()` sin retornar nunca — un proceso zombie: sin
# ventana, sin bandeja, sin hotkey, sin loop, pero vivo para siempre. Los
# fakes de este archivo no disparan `closing` automáticamente al llamar
# `destroy()` (a diferencia del backend real), así que estos tests invocan
# `_on_window_closing()` explícitamente para simular esa señal nativa.


def test_on_window_closing_no_longer_cancels_the_close_after_exit_from_tray(tmp_path):
    window, _ = _attached_window_with_core(_core(tmp_path), minimize_to_tray=True)
    fake = _FakeWebviewWindow()
    window._window = fake
    window._tray = _FakeTray()

    window._exit_from_tray()
    # Simula la señal nativa `closing` que `destroy()` -> `.Close()`
    # dispara de verdad en el backend real (WinForms), no simulada por el fake.
    result = window._on_window_closing()

    assert result is None  # deja pasar el cierre real — YA NO se cancela
    assert fake.destroyed is True


def test_shutdown_sets_the_exiting_flag(tmp_path):
    window, _ = _attached_window_with_core(_core(tmp_path), minimize_to_tray=True)

    assert window._exiting is False
    window.shutdown()
    assert window._exiting is True


def test_on_window_closing_still_hides_on_a_real_x_click_before_any_shutdown(tmp_path):
    """Regresión: el fix de "Salir" no debe romper el comportamiento normal
    de un click real en la X (nunca se llamó shutdown()/_exit_from_tray)."""
    window, _ = _attached_window_with_core(_core(tmp_path), minimize_to_tray=True)
    fake = _FakeWebviewWindow()
    window._window = fake

    result = window._on_window_closing()

    assert result is False
    assert fake.hidden is True
    assert fake.destroyed is False
    assert window._exiting is False


def test_restart_also_lets_the_real_close_through(tmp_path, monkeypatch):
    window, _ = _attached_window_with_core(_core(tmp_path), minimize_to_tray=True)
    fake = _FakeWebviewWindow()
    window._window = fake
    window._tray = _FakeTray()
    # No lanzar un segundo proceso real de JARVIS durante el test — lo único
    # bajo prueba acá es que restart() deja pasar el cierre real, no que
    # subprocess.Popen funcione.
    monkeypatch.setattr("subprocess.Popen", lambda argv: None)

    window.restart()
    result = window._on_window_closing()

    assert result is None
    assert fake.destroyed is True


def test_trigger_hotkey_routes_through_controller_toggle_window(tmp_path):
    window, _ = _attached_window_with_core(_core(tmp_path))
    fake = _FakeWebviewWindow()
    window._window = fake
    window._window_visible = False

    window._trigger_hotkey()

    assert fake.shown is True  # oculto -> el hotkey lo activa


def test_toggle_window_enables_continuous_listening_when_voice_is_ready(tmp_path):
    stt = _FakeSTTWithTranscripts({})
    listener = _FakeContinuousListener([])
    window, _ = _attached_window_with_core(
        _core(tmp_path), stt=stt, continuous_listener=listener, wake_word="jarvis"
    )
    fake = _FakeWebviewWindow()
    window._window = fake
    window._window_visible = False

    window._toggle_window()

    assert fake.shown is True
    assert window._listening_enabled is True
    assert any('"listeningMode"' in c and c.endswith("true)") for c in fake.calls)


def test_toggle_window_does_not_touch_listening_without_voice(tmp_path):
    window, _ = _attached_window_with_core(_core(tmp_path))
    fake = _FakeWebviewWindow()
    window._window = fake
    window._window_visible = False

    window._toggle_window()

    assert fake.shown is True
    assert window._listening_enabled is False


def test_toggle_window_hiding_does_not_change_listening_state(tmp_path):
    stt = _FakeSTTWithTranscripts({})
    listener = _FakeContinuousListener([])
    window, _ = _attached_window_with_core(
        _core(tmp_path), stt=stt, continuous_listener=listener, wake_word="jarvis"
    )
    fake = _FakeWebviewWindow()
    window._window = fake
    window._window_visible = True
    window._listening_enabled = True

    window._toggle_window()

    assert fake.hidden is True
    assert window._listening_enabled is True


def test_on_new_chat_pushes_clear_chat_event(tmp_path):
    window, fake_window = _attached_window_with_core(_core(tmp_path))

    window._on_new_chat()

    assert any('"clearChat"' in c for c in _dispatched_events(fake_window))


def test_has_active_task_without_agent_runtime_is_false(tmp_path):
    window, _ = _attached_window_with_core(_core(tmp_path))

    assert window._has_active_task() is False


def test_restart_argv_in_dev_mode_uses_the_same_interpreter_and_main_py(tmp_path):
    argv = JarvisWindow._restart_argv()

    assert argv[0]  # el intérprete actual
    assert argv[-1] == "--gui"
    assert "main.py" in argv[1]


def test_restart_argv_when_frozen_uses_the_packaged_executable(tmp_path, monkeypatch):
    import app.ui.window as window_module

    monkeypatch.setattr(window_module.sys, "frozen", True, raising=False)
    monkeypatch.setattr(window_module.sys, "executable", r"C:\JARVIS\JARVIS.exe")

    assert JarvisWindow._restart_argv() == [r"C:\JARVIS\JARVIS.exe"]


def test_toggle_listening_from_tray_routes_through_controller_toggle_listening_mode(tmp_path):
    window, _ = _attached_window_with_core(_core(tmp_path))

    window._toggle_listening_from_tray()

    assert window._listening_enabled is True


# --- paneles informativos (Fase 12 Definitiva) ------------------------------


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

    assert tools == [
        {"name": "echo", "description": "Devuelve el texto recibido", "risk": "SAFE", "enabled": True}
    ]


def test_get_provider_status_returns_empty_without_a_provider_status_callable(tmp_path):
    window, _ = _attached_window_with_core(_core(tmp_path))

    assert window.get_provider_status() == []


def test_get_provider_status_delegates_to_the_controller(tmp_path):
    core = _core(tmp_path)
    controller = ApplicationController(core, provider_status=lambda: [{"id": "google"}])
    window = JarvisWindow(controller, stt=None, tts=None, push_to_talk_key="f9")

    assert window.get_provider_status() == [{"id": "google"}]


def test_get_agents_lists_the_static_agent_registry(tmp_path):
    window, _ = _attached_window_with_core(_core(tmp_path))

    agents = window.get_agents()

    assert {a["id"] for a in agents} == {"coding", "research", "files", "system", "computer"}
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


def test_get_workflows_lists_stored_workflows_with_last_run(tmp_path):
    from app.memory.vault import ObsidianVault
    from app.workflows.history import WorkflowHistory, WorkflowRun
    from app.workflows.models import parse_workflow
    from app.workflows.storage import WorkflowStore

    vault = ObsidianVault(tmp_path / "vault")
    settings = _settings_with_log_dir(tmp_path)
    WorkflowStore(settings.database_path).save(parse_workflow("nombre: Diario\ntrigger: daily@08:00\npasos:\n  - {id: a, prompt: x}\n"))
    WorkflowStore(settings.database_path).save(parse_workflow("nombre: Nuevo\npasos:\n  - {id: a, prompt: x}\n  - {id: b, prompt: y}\n"))
    WorkflowHistory(settings.database_path).save(
        WorkflowRun(run_id="r1", workflow="Diario", trigger="programado", status="success",
                    started_at="2026-09-24T08:00:00")
    )
    window, _ = _attached_window_with_core(_core(tmp_path), vault=vault, settings=settings)

    filas = {w["name"]: w for w in window.get_workflows()}

    assert filas["Diario"]["trigger"] == "daily@08:00"
    assert filas["Diario"]["last_status"] == "success"
    assert filas["Nuevo"]["steps"] == 2
    assert filas["Nuevo"]["last_status"] is None


def test_get_workflows_returns_empty_without_vault(tmp_path):
    window, _ = _attached_window_with_core(_core(tmp_path))

    assert window.get_workflows() == []


async def test_run_workflow_posts_the_result_as_a_notification(tmp_path):
    from app.interfaces.tool import RiskLevel, Tool, ToolResult

    class _FakeRunWorkflow(Tool):
        name = "ejecutar_workflow"
        description = "x"
        risk_level = RiskLevel.LOW
        input_schema = {"type": "object", "properties": {}}
        nombres: list[str] = []

        async def execute(self, **kwargs):
            self.nombres.append(kwargs["nombre"])
            return ToolResult(success=True, output="Workflow 'Diario' [abc]: success")

    tool = _FakeRunWorkflow()
    core = JarvisCore(_StubProvider(), ConversationContext(tmp_path / "jarvis.db"), tools={tool.name: tool})
    init_db(tmp_path / "jarvis.db")
    window, fake_window = _attached_window(core, stt=None, tts=None)

    await window.run_workflow("Diario")

    assert tool.nombres == ["Diario"]
    assert any('"automation"' in c and "Workflow Diario" in c for c in _dispatched_events(fake_window))


async def test_run_workflow_without_the_tool_reports_unavailable(tmp_path):
    window, fake_window = _attached_window(_core(tmp_path), stt=None, tts=None)

    await window.run_workflow("Diario")

    assert any("no est" in c for c in _dispatched_events(fake_window))


# --- autostart / StartupService (Fase 12 Definitiva + Sprint Reliability) ---
# `JarvisWindow` ya no llama a `app.core.autostart`/`winreg` directamente —
# todo pasa por `StartupService` (único punto de verdad real, compartido
# con la tool `configurar_inicio_automatico`). Estos tests inyectan un
# `StartupService`-fake vía el constructor, mismo patrón de DI que el resto
# del archivo (agent_runtime, confirmation, etc.).


class _FakeStartupService:
    def __init__(self, *, enabled: bool = False, enable_succeeds: bool = True, disable_succeeds: bool = True) -> None:
        self._enabled = enabled
        self._enable_succeeds = enable_succeeds
        self._disable_succeeds = disable_succeeds
        self.enable_calls = 0
        self.disable_calls = 0

    def enable_startup(self, exe_path=None):
        from app.core.startup_service import StartupResult

        self.enable_calls += 1
        if not self._enable_succeeds:
            return StartupResult(False, False, False, "STARTUP_CONFIGURATION_FAILED: real real.")
        self._enabled = True
        return StartupResult(True, True, True, "Inicio automático con Windows activado y verificado en el registro real.")

    def disable_startup(self):
        from app.core.startup_service import StartupResult

        self.disable_calls += 1
        if not self._disable_succeeds:
            return StartupResult(False, True, False, "STARTUP_CONFIGURATION_FAILED: real real.")
        self._enabled = False
        return StartupResult(True, False, True, "Inicio automático con Windows desactivado y verificado en el registro real.")

    def is_startup_enabled(self) -> bool:
        return self._enabled


def test_enable_autostart_delegates_to_startup_service_and_returns_real_result(tmp_path):
    service = _FakeStartupService()
    window, _ = _attached_window_with_core(_core(tmp_path), startup_service=service)

    result = window.enable_autostart()

    assert service.enable_calls == 1
    assert result["success"] is True
    assert result["verified"] is True


def test_enable_autostart_honestly_reports_failure_when_verification_fails(tmp_path):
    service = _FakeStartupService(enable_succeeds=False)
    window, _ = _attached_window_with_core(_core(tmp_path), startup_service=service)

    result = window.enable_autostart()

    assert result["success"] is False
    assert "STARTUP_CONFIGURATION_FAILED" in result["message"]


def test_disable_autostart_delegates_to_startup_service(tmp_path):
    service = _FakeStartupService(enabled=True)
    window, _ = _attached_window_with_core(_core(tmp_path), startup_service=service)

    result = window.disable_autostart()

    assert service.disable_calls == 1
    assert result["success"] is True


def test_is_autostart_enabled_reflects_the_real_service_state(tmp_path):
    service = _FakeStartupService(enabled=True)
    window, _ = _attached_window_with_core(_core(tmp_path), startup_service=service)

    assert window.is_autostart_enabled() is True


def test_window_without_an_injected_startup_service_builds_a_real_one(tmp_path):
    """Sin inyección explícita, `JarvisWindow` arma un `StartupService` real
    (no `None`, no un stub silencioso) — mismo patrón que `AgentRuntime`/
    `confirmation` en el resto del archivo."""
    from app.core.startup_service import StartupService

    window, _ = _attached_window_with_core(_core(tmp_path))

    assert isinstance(window._startup_service, StartupService)


def test_default_exe_path_uses_sys_executable_when_frozen(monkeypatch):
    import app.core.startup_service as startup_module

    monkeypatch.setattr(startup_module.sys, "frozen", True, raising=False)
    monkeypatch.setattr(startup_module.sys, "executable", r"C:\JARVIS\JARVIS.exe")

    assert startup_module.default_exe_path() == r"C:\JARVIS\JARVIS.exe"


def test_default_server_exe_path_uses_sys_executable_plus_server_when_frozen(monkeypatch):
    import app.core.startup_service as startup_module

    monkeypatch.setattr(startup_module.sys, "frozen", True, raising=False)
    monkeypatch.setattr(startup_module.sys, "executable", r"C:\JARVIS\JARVIS.exe")

    assert startup_module.default_server_exe_path() == r'"C:\JARVIS\JARVIS.exe" --server'


def test_default_exe_path_points_to_main_py_in_dev_mode():
    from app.core.startup_service import default_exe_path

    assert "main.py" in default_exe_path()
    assert "--gui" in default_exe_path()


def _settings_with_log_dir(tmp_path):
    from app.core.config import Settings

    return Settings(
        llm_provider="google", model="m", google_api_key="", groq_api_key="",
        openrouter_api_key="", anthropic_api_key="", openai_api_key="", openai_model="gpt-4o-mini", nvidia_api_key="",
        nvidia_model="m", nvidia_base_url="u", ollama_enabled=False,
        ollama_model="m", ollama_base_url="u", ai_cost_mode="free_only",
        obsidian_vault_path=tmp_path, workspace_path=tmp_path, documents_allowed_paths=(),
        stt_provider="local", tts_provider="local", tts_voice="v", wake_word="jarvis",
        push_to_talk_key="f9", stt_model="base", stt_language="es",
        confirm_medium_risk=True, enable_blocked_tools=False,
        automation_check_interval_seconds=30, timezone="UTC", automation_run_on_first_check=False,
        debug=False, database_path=tmp_path / "db.sqlite", log_dir=tmp_path / "logs", log_level="INFO",
        minimize_to_tray=True, global_hotkey="<ctrl>+<alt>+j",
        desktop_ipc_port=48765, start_minimized=False,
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


# --- confirmaciones (Fase 5) -------------------------------------------------


def test_respond_confirmation_true_delegates_to_controller_confirm_action(tmp_path):
    class _FakeConfirmation:
        def __init__(self) -> None:
            self.resolved: tuple[str, bool] | None = None

        def resolve(self, request_id: str, answer: bool) -> None:
            self.resolved = (request_id, answer)

    confirmation = _FakeConfirmation()
    controller = _controller_for(_core(tmp_path), confirmation=confirmation)
    window = JarvisWindow(controller, stt=None, tts=None, push_to_talk_key="f9", confirmation=confirmation)

    window.respond_confirmation("req-1", True)

    assert confirmation.resolved == ("req-1", True)


def test_respond_confirmation_false_delegates_to_controller_cancel_action(tmp_path):
    class _FakeConfirmation:
        def __init__(self) -> None:
            self.resolved: tuple[str, bool] | None = None

        def resolve(self, request_id: str, answer: bool) -> None:
            self.resolved = (request_id, answer)

    confirmation = _FakeConfirmation()
    controller = _controller_for(_core(tmp_path), confirmation=confirmation)
    window = JarvisWindow(controller, stt=None, tts=None, push_to_talk_key="f9", confirmation=confirmation)

    window.respond_confirmation("req-1", False)

    assert confirmation.resolved == ("req-1", False)


# --- automatizaciones (Fase 8) -----------------------------------------------


def test_constructing_window_with_automation_engine_wires_on_result(tmp_path):
    engine = AutomationEngine(ObsidianVault(tmp_path / "vault"), core_factory=lambda: _core(tmp_path))
    controller = _controller_for(_core(tmp_path))

    window = JarvisWindow(
        controller, stt=None, tts=None, push_to_talk_key="f9", automation_engine=engine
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
    window, fake_window = _attached_window_with_core(_core(tmp_path))

    window.toggle_listening(True)
    assert window._listening_enabled is True
    assert any('"listeningMode"' in c and "true" in c for c in _dispatched_events(fake_window))

    window.toggle_listening(False)
    assert window._listening_enabled is False
    assert any('"listeningMode"' in c and "false" in c for c in _dispatched_events(fake_window))


def test_toggle_listening_without_argument_flips_current_state(tmp_path):
    window, _ = _attached_window_with_core(_core(tmp_path))

    window.toggle_listening()
    assert window._listening_enabled is True

    window.toggle_listening()
    assert window._listening_enabled is False


def test_start_voice_loops_does_nothing_without_a_running_loop(tmp_path):
    # `_attached_window_with_core` no fija `window._loop` (a diferencia de
    # `_attached_window`) — simula el estado real entre que se construye
    # `JarvisWindow` y que `_start_backend` corre por primera vez.
    window, _ = _attached_window_with_core(_core(tmp_path))

    window.start_voice_loops()  # no debe lanzar


async def test_start_voice_loops_schedules_loops_after_deferred_voice_load(tmp_path):
    # Reproduce la carga diferida real (main._init_voice_providers):
    # la ventana se construye SIN stt/continuous_listener (como hace
    # _run_gui antes de que Whisper termine de cargar en background), y
    # recién después se asignan como atributos.
    window, _ = _attached_window(_core(tmp_path), stt=None, tts=None, continuous_listener=None)
    assert window._background_tasks == []

    listener = _FakeContinuousListener([np.array([0.1], dtype=np.float32)])
    stt = _FakeSTTWithTranscripts({})
    window._stt = stt
    window._continuous_listener = listener

    window.start_voice_loops()
    await asyncio.sleep(0)  # deja correr el callback agendado con call_soon_threadsafe

    assert len(window._background_tasks) == 2
    for task in window._background_tasks:
        task.cancel()
    for task in window._background_tasks:
        try:
            await task
        except asyncio.CancelledError:
            pass


async def test_start_voice_loops_pushes_voice_ready_event(tmp_path):
    listener = _FakeContinuousListener([np.array([0.1], dtype=np.float32)])
    stt = _FakeSTTWithTranscripts({})
    window, fake_window = _attached_window(_core(tmp_path), stt=None, tts=None, continuous_listener=None)
    window._stt = stt
    window._tts = _FakeTTS()
    window._continuous_listener = listener

    window.start_voice_loops()
    await asyncio.sleep(0)

    assert any(
        '"voiceReady"' in c and '"voiceEnabled": true' in c and '"wakeWordEnabled": true' in c
        for c in _dispatched_events(fake_window)
    )
    for task in window._background_tasks:
        task.cancel()
    for task in window._background_tasks:
        try:
            await task
        except asyncio.CancelledError:
            pass


async def test_start_voice_loops_auto_enables_listening_when_configured(tmp_path):
    import dataclasses

    settings = dataclasses.replace(_settings_with_log_dir(tmp_path), voice_auto_listen=True)
    listener = _FakeContinuousListener([np.array([0.1], dtype=np.float32)])
    stt = _FakeSTTWithTranscripts({})
    window, _ = _attached_window(
        _core(tmp_path), stt=None, tts=None, continuous_listener=None, settings=settings
    )
    window._stt = stt
    window._continuous_listener = listener
    assert window._listening_enabled is False

    window.start_voice_loops()
    await asyncio.sleep(0)

    assert window._listening_enabled is True
    for task in window._background_tasks:
        task.cancel()
    for task in window._background_tasks:
        try:
            await task
        except asyncio.CancelledError:
            pass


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


async def test_wake_word_loop_sends_utterances_without_the_wake_word_when_mic_is_manually_on(tmp_path):
    # Antes esto se ignoraba (exigía la wake word dentro de la frase). Ya
    # no: con el mic prendido a propósito (click manual), esa acción
    # explícita YA es la señal de que va dirigido a JARVIS — exigir además
    # la wake word hacía que Whisper la transcribiera mal ("yarbis",
    # "charbís") y se perdieran frases reales en silencio (verificado en
    # vivo, ver comentario en _wake_word_loop).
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

    assert any('"user"' in c and "el clima esta lindo hoy" in c for c in _dispatched_events(fake_window))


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


# --- Fase G: Voice UX / STT Feedback -----------------------------------------


def test_on_voice_stage_pushes_the_stage_name(tmp_path):
    window, fake_window = _attached_window_with_core(_core(tmp_path))

    window._on_voice_stage(Event("voice.transcribing", {}))

    assert any('"voiceStage"' in c and '"transcribing"' in c for c in _dispatched_events(fake_window))


def test_on_voice_stage_includes_text_when_present(tmp_path):
    window, fake_window = _attached_window_with_core(_core(tmp_path))

    window._on_voice_stage(Event("voice.transcription_ready", {"text": "hola jarvis"}))

    assert any('"text": "hola jarvis"' in c for c in _dispatched_events(fake_window))


def test_on_voice_stage_omits_text_when_absent(tmp_path):
    window, fake_window = _attached_window_with_core(_core(tmp_path))

    window._on_voice_stage(Event("voice.transcription_empty", {}))

    calls = _dispatched_events(fake_window)
    assert any('"voiceStage"' in c and '"transcription_empty"' in c for c in calls)
    assert not any('"text"' in c for c in calls)


async def test_voice_loop_with_empty_transcript_reports_transcription_empty_and_never_sends(tmp_path):
    stt = _FakeSTTWithRecorder(np.zeros(0, dtype=np.float32), "")
    window, fake_window = _attached_window(_core(tmp_path), stt=stt, tts=None)

    task = asyncio.ensure_future(window._voice_loop())
    try:
        await asyncio.sleep(0.05)
    finally:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    calls = _dispatched_events(fake_window)
    assert any('"voiceStage"' in c and '"transcription_empty"' in c for c in calls)
    assert not any('"message"' in c and '"user"' in c for c in calls)


async def test_voice_loop_empty_transcript_never_touches_conversation_context(tmp_path):
    core = _core(tmp_path)
    stt = _FakeSTTWithRecorder(np.zeros(0, dtype=np.float32), "")
    window, _ = _attached_window(core, stt=stt, tts=None)

    task = asyncio.ensure_future(window._voice_loop())
    try:
        await asyncio.sleep(0.05)
    finally:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    assert core._context.messages == []


async def test_voice_loop_with_real_transcript_reports_transcription_ready_then_sends(tmp_path):
    audio = np.array([0.1], dtype=np.float32)
    stt = _FakeSTTWithRecorder(audio, "hola jarvis")
    window, fake_window = _attached_window(_core(tmp_path), stt=stt, tts=None)

    task = asyncio.ensure_future(window._voice_loop())
    try:
        await asyncio.sleep(0.05)
    finally:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    calls = _dispatched_events(fake_window)
    assert any('"voiceStage"' in c and '"transcription_ready"' in c and "hola jarvis" in c for c in calls)
    assert any('"user"' in c and "hola jarvis" in c for c in calls)


async def test_wake_word_loop_fires_audio_detected_when_speech_starts(tmp_path):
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
    assert any('"voiceStage"' in c and '"audio_detected"' in c for c in calls)
    assert any('"voiceStage"' in c and '"transcription_ready"' in c for c in calls)


async def test_wake_word_loop_reports_transcription_empty_when_command_after_greeting_is_unintelligible(tmp_path):
    audio_wake = np.array([0.1], dtype=np.float32)
    audio_unintelligible = np.array([0.2], dtype=np.float32)  # no está en el mapeo de STT -> transcribe a ""
    listener = _FakeContinuousListener([audio_wake, audio_unintelligible])
    stt = _FakeSTTWithTranscripts({audio_wake.tobytes(): "jarvis"})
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

    calls = _dispatched_events(fake_window)
    assert any('"voiceStage"' in c and '"transcription_empty"' in c for c in calls)
    assert not any('"message"' in c and '"user"' in c for c in calls)


async def test_wake_word_loop_does_not_report_transcription_empty_for_ambient_audio_without_wake_word(tmp_path):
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

    assert not any('"transcription_empty"' in c for c in _dispatched_events(fake_window))


# --- Mission Control (Fase GUI): AgentRuntime conectado a la GUI -------------


async def test_start_task_without_agent_runtime_reports_unavailable(tmp_path):
    window, _ = _attached_window(_core(tmp_path), stt=None, tts=None)

    result = window.start_task("hacer algo")

    assert "error" in result
    assert window.get_current_task() is None


async def test_start_task_rejects_blank_description(tmp_path):
    main_dir, task_dir = tmp_path / "main", tmp_path / "task"
    main_dir.mkdir()
    task_dir.mkdir()
    bus = EventBus()
    runtime = AgentRuntime(lambda: _core(task_dir), bus, task_timeout_seconds=5.0)
    window, _ = _attached_window_with_agent(_core(main_dir), runtime, bus, stt=None, tts=None)

    result = window.start_task("   ")

    assert "error" in result


async def test_start_task_creates_and_runs_a_real_task_to_completion(tmp_path):
    main_dir, task_dir = tmp_path / "main", tmp_path / "task"
    main_dir.mkdir()
    task_dir.mkdir()
    bus = EventBus()
    runtime = AgentRuntime(lambda: _core(task_dir, _StubProvider("listo")), bus, task_timeout_seconds=5.0)
    window, _ = _attached_window_with_agent(_core(main_dir), runtime, bus, stt=None, tts=None)

    result = window.start_task("hacer algo simple")
    assert result["status"] == "pending"
    task_id = result["task_id"]
    assert window._current_task_id == task_id

    for _ in range(50):
        await asyncio.sleep(0.02)
        current = window.get_current_task()
        if current is not None and current["status"] == "completed":
            break

    task = window.get_current_task()
    assert task is not None and task["status"] == "completed"
    assert task_id in [t["task_id"] for t in window.get_recent_tasks()]
    assert any(entry.get("type") == "task.completed" for entry in window.get_recent_activity())


async def test_cancel_current_task_without_a_running_task_returns_false(tmp_path):
    main_dir, task_dir = tmp_path / "main", tmp_path / "task"
    main_dir.mkdir()
    task_dir.mkdir()
    bus = EventBus()
    runtime = AgentRuntime(lambda: _core(task_dir), bus, task_timeout_seconds=5.0)
    window, _ = _attached_window_with_agent(_core(main_dir), runtime, bus, stt=None, tts=None)

    assert window.cancel_current_task() is False


async def test_cancel_current_task_really_cancels_a_running_task(tmp_path):
    main_dir, task_dir = tmp_path / "main", tmp_path / "task"
    main_dir.mkdir()
    task_dir.mkdir()
    bus = EventBus()
    runtime = AgentRuntime(lambda: _core(task_dir, _SlowProvider(5.0)), bus, task_timeout_seconds=30.0)
    window, _ = _attached_window_with_agent(_core(main_dir), runtime, bus, stt=None, tts=None)

    result = window.start_task("tarea larga")
    task_id = result["task_id"]
    await asyncio.sleep(0.1)  # deja que el intento arranque de verdad (core.think en curso)

    assert window.cancel_current_task() is True

    for _ in range(50):
        await asyncio.sleep(0.02)
        current = window.get_current_task()
        if current is not None and current["status"] == "cancelled":
            break

    task = window.get_current_task()
    assert task is not None and task["status"] == "cancelled"
    assert task["task_id"] == task_id


# --- Voz -> tareas de agente (Fase Autonomous Engineering Loop) -------------


def test_task_voice_summary_completed_with_verification():
    from app.agent.task import Task, TaskStatus

    task = Task(description="x")
    task.status = TaskStatus.COMPLETED
    task.verification = {"verified": True, "reason": "42 test(s) pasando, 0 fallando."}

    assert JarvisWindow._task_voice_summary(task) == "Listo. 42 test(s) pasando, 0 fallando."


def test_task_voice_summary_completed_without_verification():
    from app.agent.task import Task, TaskStatus

    task = Task(description="x")
    task.status = TaskStatus.COMPLETED

    assert JarvisWindow._task_voice_summary(task) == "Listo, la tarea se completó."


def test_task_voice_summary_failed_prefers_the_real_verification_reason():
    from app.agent.task import Task, TaskStatus

    task = Task(description="x")
    task.status = TaskStatus.FAILED
    task.errors.append("otro error genérico previo")
    task.verification = {"verified": False, "reason": "Quedan 2 test(s) fallando según la última corrida real."}

    resumen = JarvisWindow._task_voice_summary(task)

    assert "Quedan 2 test(s) fallando" in resumen


def test_task_voice_summary_failed_without_verification_uses_last_error():
    from app.agent.task import Task, TaskStatus

    task = Task(description="x")
    task.status = TaskStatus.FAILED
    task.errors.append("el proveedor está caído")

    resumen = JarvisWindow._task_voice_summary(task)

    assert "el proveedor está caído" in resumen


def test_task_voice_summary_cancelled():
    from app.agent.task import Task, TaskStatus

    task = Task(description="x")
    task.status = TaskStatus.CANCELLED

    assert JarvisWindow._task_voice_summary(task) == "Cancelé la tarea."


async def test_voice_loop_routes_debug_style_utterance_to_a_real_task_instead_of_chat(tmp_path):
    main_dir, task_dir = tmp_path / "main", tmp_path / "task"
    main_dir.mkdir()
    task_dir.mkdir()
    bus = EventBus()
    runtime = AgentRuntime(lambda: _core(task_dir, _StubProvider("listo")), bus, task_timeout_seconds=5.0)
    audio = np.array([0.1], dtype=np.float32)
    stt = _FakeSTTWithRecorder(audio, "corrige los errores de mi proyecto")
    tts = _FakeTTS()
    window, fake_window = _attached_window_with_agent(
        _core(main_dir), runtime, bus, stt=stt, tts=tts,
    )

    voice_task = asyncio.ensure_future(window._voice_loop())
    try:
        for _ in range(100):
            await asyncio.sleep(0.02)
            if window._current_task_id is not None:
                current = window.get_current_task()
                if current is not None and current["status"] in ("completed", "failed"):
                    break
    finally:
        voice_task.cancel()
        try:
            await voice_task
        except asyncio.CancelledError:
            pass

    assert window._current_task_id is not None
    task = window.get_current_task()
    assert task is not None
    assert task["description"] == "corrige los errores de mi proyecto"
    # nunca se mandó como mensaje de chat normal
    calls = _dispatched_events(fake_window)
    assert not any('"user"' in c and "corrige los errores" in c for c in calls)
    assert tts.spoken  # se anunció algo real por voz al terminar


def test_is_engineering_request_matches_both_debug_and_build_requests():
    assert JarvisWindow._is_engineering_request("Corrige los errores de mi proyecto") is True
    assert JarvisWindow._is_engineering_request("Créame una función que valide un correo.") is True
    assert JarvisWindow._is_engineering_request("¿Cómo estás?") is False
    assert JarvisWindow._is_engineering_request("Hola JARVIS") is False


async def test_wake_word_loop_routes_debug_style_utterance_to_a_real_task(tmp_path):
    main_dir, task_dir = tmp_path / "main", tmp_path / "task"
    main_dir.mkdir()
    task_dir.mkdir()
    bus = EventBus()
    runtime = AgentRuntime(lambda: _core(task_dir, _StubProvider("listo")), bus, task_timeout_seconds=5.0)
    audio = np.array([0.1], dtype=np.float32)
    listener = _FakeContinuousListener([audio])
    stt = _FakeSTTWithTranscripts({audio.tobytes(): "jarvis corrige los errores de mi proyecto"})
    tts = _FakeTTS()
    window, _ = _attached_window_with_agent(
        _core(main_dir), runtime, bus, stt=stt, tts=tts, continuous_listener=listener, wake_word="jarvis",
    )
    window.toggle_listening(True)

    wake_task = asyncio.ensure_future(window._wake_word_loop())
    try:
        for _ in range(100):
            await asyncio.sleep(0.02)
            if window._current_task_id is not None:
                current = window.get_current_task()
                if current is not None and current["status"] in ("completed", "failed"):
                    break
    finally:
        wake_task.cancel()
        try:
            await wake_task
        except asyncio.CancelledError:
            pass

    assert window._current_task_id is not None
    task = window.get_current_task()
    assert task is not None
    # La wake word ya no se recorta del texto (ver _wake_word_loop): con el
    # mic prendido manualmente, todo lo dicho se manda tal cual, wake word
    # incluida si el usuario la dijo.
    assert task["description"] == "jarvis corrige los errores de mi proyecto"


# --- WAITING_INPUT por voz (sprint de Reliability) ---------------------------


class _AskThenAnswerProvider(LLMProvider):
    def __init__(self) -> None:
        self._awaiting_tool_result = False
        self._asked = False

    async def generate(self, messages, tools=None) -> LLMResponse:
        if self._awaiting_tool_result:
            self._awaiting_tool_result = False
            return LLMResponse(content="Listo.")
        instruccion = messages[-1].content if messages else ""
        if "Esta es su respuesta real" in instruccion:
            return LLMResponse(content="Gracias, listo.")
        if not self._asked:
            self._asked = True
            self._awaiting_tool_result = True
            from app.interfaces.llm_provider import ToolCall

            return LLMResponse(
                content="",
                tool_calls=[ToolCall(id="q", name="preguntar_usuario", input={"pregunta": "¿Qué nombre quieres usar?"})],
            )
        return LLMResponse(content="Listo.")


def _core_with_ask_user(tmp_path, provider) -> JarvisCore:
    from app.tools.ask_user import AskUserTool

    db_path = tmp_path / "jarvis.db"
    init_db(db_path)
    context = ConversationContext(db_path)
    return JarvisCore(provider, context, tools={"preguntar_usuario": AskUserTool()})


def test_current_task_is_waiting_input_reflects_real_status(tmp_path):
    from app.agent.task import Task, TaskStatus

    window, _ = _attached_window_with_core(_core(tmp_path))
    task = Task(description="x")
    task.status = TaskStatus.WAITING_INPUT

    class _FakeRuntime:
        def get_task(self, task_id):
            return task if task_id == "t-1" else None

    window._agent_runtime = _FakeRuntime()
    window._current_task_id = "t-1"

    assert window._current_task_is_waiting_input() is True

    task.status = TaskStatus.EXECUTING
    assert window._current_task_is_waiting_input() is False


def test_provide_task_input_without_agent_runtime_returns_false(tmp_path):
    window, _ = _attached_window_with_core(_core(tmp_path))

    assert window.provide_task_input("Orion") is False


async def test_voice_loop_routes_a_spoken_answer_to_provide_task_input_and_resumes(tmp_path):
    main_dir, task_dir = tmp_path / "main", tmp_path / "task"
    main_dir.mkdir()
    task_dir.mkdir()
    bus = EventBus()
    provider = _AskThenAnswerProvider()
    runtime = AgentRuntime(lambda: _core_with_ask_user(task_dir, provider), bus, task_timeout_seconds=5.0)
    window, _ = _attached_window_with_agent(_core(main_dir), runtime, bus, stt=None, tts=None)

    # Arranca la tarea real (no por voz, directo por start_task, para
    # aislar específicamente el camino de la RESPUESTA por voz).
    window.start_task("Necesito ayuda con algo")
    for _ in range(100):
        await asyncio.sleep(0.02)
        current = window.get_current_task()
        if current is not None and current["status"] == "waiting_input":
            break
    assert window.get_current_task()["status"] == "waiting_input"

    audio = np.array([0.1], dtype=np.float32)
    stt = _FakeSTTWithRecorder(audio, "Orion")
    window._stt = stt

    voice_task = asyncio.ensure_future(window._voice_loop())
    try:
        for _ in range(100):
            await asyncio.sleep(0.02)
            current = window.get_current_task()
            if current is not None and current["status"] == "completed":
                break
    finally:
        voice_task.cancel()
        try:
            await voice_task
        except asyncio.CancelledError:
            pass

    final = window.get_current_task()
    assert final is not None and final["status"] == "completed"
    assert final["pending_question"] is None


def test_get_current_task_without_agent_runtime_is_none(tmp_path):
    window, _ = _attached_window_with_core(_core(tmp_path))

    assert window.get_current_task() is None


def test_get_recent_tasks_without_agent_runtime_is_empty(tmp_path):
    window, _ = _attached_window_with_core(_core(tmp_path))

    assert window.get_recent_tasks() == []


def test_on_tool_event_finished_renders_chat_bubble_and_records_activity(tmp_path):
    window, fake_window = _attached_window_with_core(_core(tmp_path))

    window._on_tool_event(Event("tool.started", {"tool": "leer_archivo", "parameters": {"ruta": "x.txt"}}))
    window._on_tool_event(Event("tool.finished", {"tool": "leer_archivo", "success": True, "result": "contenido"}))

    calls = _dispatched_events(fake_window)
    assert any('"role": "tool"' in c and "leer_archivo" in c and "OK" in c for c in calls)
    activity = window.get_recent_activity()
    assert [entry["type"] for entry in activity] == ["tool.started", "tool.finished"]


def test_on_tool_event_started_does_not_render_a_chat_bubble(tmp_path):
    window, fake_window = _attached_window_with_core(_core(tmp_path))

    window._on_tool_event(Event("tool.started", {"tool": "leer_archivo", "parameters": {}}))

    assert not any('"role": "tool"' in c for c in _dispatched_events(fake_window))
    assert len(window.get_recent_activity()) == 1


def test_activity_feed_is_bounded_to_200_entries(tmp_path):
    window, _ = _attached_window_with_core(_core(tmp_path))

    for i in range(250):
        window._on_tool_event(Event("tool.started", {"tool": f"herramienta-{i}", "parameters": {}}))

    activity = window.get_recent_activity()
    assert len(activity) == 200
    assert activity[-1]["tool"] == "herramienta-249"  # se recortan las más viejas, no las nuevas


def test_on_task_event_pushes_live_task_snapshot_for_the_current_task(tmp_path):
    from app.agent.task import Task, TaskStatus

    window, fake_window = _attached_window_with_core(_core(tmp_path))
    task = Task(description="algo", task_id="t-1", status=TaskStatus.COMPLETED)

    class _FakeRuntime:
        def get_task(self, task_id: str) -> Task | None:
            return task if task_id == "t-1" else None

    window._agent_runtime = _FakeRuntime()
    window._current_task_id = "t-1"

    window._on_task_event(Event("task.completed", {"task_id": "t-1", "status": "completed"}))

    calls = _dispatched_events(fake_window)
    assert any('"task"' in c and '"t-1"' in c and '"completed"' in c for c in calls)
    assert any(entry.get("type") == "task.completed" for entry in window.get_recent_activity())


def test_on_task_event_for_a_different_task_still_logs_activity_but_does_not_push_a_snapshot(tmp_path):
    window, fake_window = _attached_window_with_core(_core(tmp_path))
    window._current_task_id = "t-1"

    window._on_task_event(Event("task.started", {"task_id": "t-2", "status": "pending"}))

    assert not any('"task"' in c for c in _dispatched_events(fake_window))
    assert any(entry.get("task_id") == "t-2" for entry in window.get_recent_activity())


def test_set_tool_enabled_toggles_the_real_tool_router(tmp_path):
    core = JarvisCore(_StubProvider(), _make_context(tmp_path), tools={"echo": _EchoTool()})
    window, _ = _attached_window_with_core(core)

    window.set_tool_enabled("echo", False)
    assert core.tool_router.is_enabled("echo") is False

    window.set_tool_enabled("echo", True)
    assert core.tool_router.is_enabled("echo") is True


def test_cancel_confirmation_denies_and_cancels_the_current_task(tmp_path):
    class _FakeConfirmation:
        def __init__(self) -> None:
            self.resolved: tuple[str, bool] | None = None

        def resolve(self, request_id: str, answer: bool) -> None:
            self.resolved = (request_id, answer)

    confirmation = _FakeConfirmation()
    controller = _controller_for(_core(tmp_path), confirmation=confirmation)
    window = JarvisWindow(controller, stt=None, tts=None, push_to_talk_key="f9", confirmation=confirmation)
    cancelled_calls: list[bool] = []
    window.cancel_current_task = lambda: cancelled_calls.append(True) or True

    window.cancel_confirmation("req-1")

    assert confirmation.resolved == ("req-1", False)
    assert cancelled_calls == [True]


def test_list_workspace_files_without_settings_reports_unavailable(tmp_path):
    window, _ = _attached_window_with_core(_core(tmp_path))

    result = window.list_workspace_files()

    assert result["entries"] == []
    assert "error" in result


def test_list_workspace_files_lists_the_workspace_root_by_default(tmp_path):
    (tmp_path / "a.txt").write_text("hola", encoding="utf-8")
    (tmp_path / "sub").mkdir()
    settings = _settings_with_log_dir(tmp_path)
    window, _ = _attached_window_with_core(_core(tmp_path), settings=settings)

    result = window.list_workspace_files()

    names = {entry["name"]: entry["is_dir"] for entry in result["entries"]}
    assert names["a.txt"] is False
    assert names["sub"] is True


def test_list_workspace_files_denies_paths_outside_allowed_roots(tmp_path):
    settings = _settings_with_log_dir(tmp_path)
    window, _ = _attached_window_with_core(_core(tmp_path), settings=settings)

    result = window.list_workspace_files(str(tmp_path.parent))

    assert result["entries"] == []
    assert "error" in result


def test_list_workspace_files_reports_parent_for_upward_navigation(tmp_path):
    (tmp_path / "sub").mkdir()
    settings = _settings_with_log_dir(tmp_path)
    window, _ = _attached_window_with_core(_core(tmp_path), settings=settings)

    root_result = window.list_workspace_files()
    sub_result = window.list_workspace_files(str(tmp_path / "sub"))

    assert sub_result["parent"] == root_result["path"]


# --- OpenCode Autonomous Worker (Fase 13) -----------------------------------


class _FakeOpenCodeManager:
    """Doble de `OpenCodeManager` para las tools GUI de `JarvisWindow` — solo
    necesita responder a los métodos que `oc_*` llama, sin tocar un
    subprocess real."""

    def __init__(self) -> None:
        self.created: list[tuple[str, str]] = []
        self.start_calls: list[tuple[str, Any]] = []
        self.cancel_calls: list[str] = []
        self._sessions: dict[str, Any] = {}

    def create_session(self, project_path: str, task: str, tags=None):
        from app.opencode.manager import OpenCodeSession

        self.created.append((project_path, task))
        session = OpenCodeSession(session_id="oc_win0001", project_path=project_path, task=task)
        self._sessions[session.session_id] = session
        return session

    def start_session(self, session_id: str, loop) -> bool:
        self.start_calls.append((session_id, loop))
        return True

    def list_sessions(self):
        return list(self._sessions.values())

    def cancel_session(self, session_id: str) -> bool:
        self.cancel_calls.append(session_id)
        return True

    def get_session_log(self, session_id: str, tail: int = 50) -> str:
        return "log de prueba"


def test_oc_start_session_without_manager_reports_unavailable(tmp_path):
    window, _ = _attached_window_with_core(_core(tmp_path))

    result = window.oc_start_session(str(tmp_path), "una tarea")

    assert result["success"] is False


async def test_oc_start_session_without_loop_reports_still_starting(tmp_path):
    window, _ = _attached_window_with_core(_core(tmp_path), opencode_manager=_FakeOpenCodeManager())
    window._loop = None

    result = window.oc_start_session(str(tmp_path), "una tarea")

    assert result["success"] is False


async def test_oc_start_session_uses_the_shared_manager_and_window_loop(tmp_path):
    manager = _FakeOpenCodeManager()
    window, _ = _attached_window(_core(tmp_path), stt=None, tts=None, opencode_manager=manager)

    result = window.oc_start_session(str(tmp_path), "implementar X")

    assert result["success"] is True
    assert result["session_id"] == "oc_win0001"
    assert manager.created == [(str(tmp_path), "implementar X")]
    session_id, loop = manager.start_calls[0]
    assert session_id == "oc_win0001"
    assert loop is window._loop


def test_oc_get_sessions_without_manager_returns_empty_list(tmp_path):
    window, _ = _attached_window_with_core(_core(tmp_path))

    assert window.oc_get_sessions() == []


def test_oc_get_sessions_delegates_to_the_shared_manager(tmp_path):
    manager = _FakeOpenCodeManager()
    manager.create_session(str(tmp_path), "tarea")
    window, _ = _attached_window_with_core(_core(tmp_path), opencode_manager=manager)

    sessions = window.oc_get_sessions()

    assert len(sessions) == 1
    assert sessions[0]["session_id"] == "oc_win0001"


def test_oc_cancel_session_without_manager_returns_false(tmp_path):
    window, _ = _attached_window_with_core(_core(tmp_path))

    assert window.oc_cancel_session("oc_win0001") is False


def test_oc_cancel_session_delegates_to_the_shared_manager(tmp_path):
    manager = _FakeOpenCodeManager()
    window, _ = _attached_window_with_core(_core(tmp_path), opencode_manager=manager)

    assert window.oc_cancel_session("oc_win0001") is True
    assert manager.cancel_calls == ["oc_win0001"]


def test_oc_get_log_without_manager_returns_empty_string(tmp_path):
    window, _ = _attached_window_with_core(_core(tmp_path))

    assert window.oc_get_log("oc_win0001") == ""


def test_on_opencode_status_ignores_non_terminal_states(tmp_path):
    window, fake_window = _attached_window_with_core(_core(tmp_path))

    window._on_opencode_status(
        Event("opencode.session_status", {"session_id": "oc_win0001", "status": "running", "task": "x"})
    )

    assert not any('"automation"' in c for c in _dispatched_events(fake_window))


async def test_on_opencode_status_announces_completion_in_chat(tmp_path):
    window, fake_window = _attached_window(_core(tmp_path), stt=None, tts=None)

    window._on_opencode_status(
        Event(
            "opencode.session_status",
            {
                "session_id": "oc_win0001",
                "status": "completed",
                "task": "implementar X",
                "result_summary": "listo, todo funcionando",
            },
        )
    )
    await asyncio.sleep(0)  # deja correr la task de `speak_only` agendada

    calls = _dispatched_events(fake_window)
    assert any('"automation"' in c and "oc_win0001" in c and "listo, todo funcionando" in c for c in calls)
