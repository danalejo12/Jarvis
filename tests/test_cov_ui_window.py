"""Cobertura de `JarvisWindow` (ciclo de vida, loops de voz, tareas, paneles)
en las ramas que la suite existente no ejercitaba. Todo con fakes: nunca
se abre una ventana real ni se toca hardware/archivos del usuario."""
from __future__ import annotations

import asyncio
import json
import threading
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

import app.ui.window as window_mod
from app.agent.task import Task, TaskStatus
from app.ai.context import ConversationContext
from app.ai.jarvis_core import JarvisCore
from app.application.controller import ApplicationController
from app.application.events import Event
from app.application.state import JarvisState
from app.automation.models import Automation
from app.automation.storage import save_automation
from app.database.db import init_db
from app.interfaces.tool import RiskLevel, Tool, ToolResult
from app.memory.vault import CATEGORIES, ObsidianVault
from app.ui.gui_confirmation import GuiConfirmationProvider
from app.ui.window import JarvisWindow, _Api
from tests.test_ui_window import (
    _FailingProvider,
    _FakeLoop,
    _FakeOpenCodeManager,
    _FakeWebviewWindow,
    _StubProvider,
    _attached_window,
    _attached_window_with_core,
    _core,
    _settings_with_log_dir,
)


_REAL_NEW_EVENT_LOOP = asyncio.new_event_loop


class _Stop(Exception):
    """Corta un loop infinito de voz de forma determinista."""


class _StoppableTTS:
    def __init__(self) -> None:
        self.stopped = 0

    async def speak(self, text: str, on_word: Any = None) -> None:
        return None

    async def stop(self) -> None:
        self.stopped += 1


class _OneShotRecorder:
    """Primera pulsación devuelve `audio`; la segunda corta el loop."""

    def __init__(self, audio: np.ndarray) -> None:
        self._audio = audio
        self.presses = 0

    def wait_for_key_press(self) -> None:
        self.presses += 1
        if self.presses > 1:
            raise _Stop

    def record_while_held(self, on_level: Any = None) -> np.ndarray:
        return self._audio


class _SttWithRecorder:
    def __init__(self, recorder: Any, transcript: str) -> None:
        self.recorder = recorder
        self._transcript = transcript

    async def transcribe(self, audio: np.ndarray) -> str:
        return self._transcript


class _ScriptedListener:
    """`record_utterance` devuelve cada array en orden y después corta el loop.
    No llama a `on_speech_start` a propósito, para no mover el estado."""

    def __init__(self, utterances: list[np.ndarray]) -> None:
        self._utterances = list(utterances)

    def record_utterance(self, stop_event, on_speech_start=None, on_level=None) -> np.ndarray:
        if not self._utterances:
            raise _Stop
        return self._utterances.pop(0)


class _MapStt:
    def __init__(self, mapping: dict[bytes, str]) -> None:
        self._mapping = mapping

    async def transcribe(self, audio: np.ndarray) -> str:
        return self._mapping.get(audio.tobytes(), "")


def _audio(value: float) -> np.ndarray:
    return np.array([value], dtype=np.float32)


def _pushes(fake_window, event: str) -> list[Any]:
    out = []
    prefix = f"window.jarvisUI.dispatch({json.dumps(event)}, "
    for call in fake_window.calls:
        if call.startswith(prefix):
            out.append(json.loads(call[len(prefix):-1]))
    return out


def _window_with(core: JarvisCore, *, tts: Any = None, **kwargs: Any):
    """Ventana con loop real y controller que habla por `tts` (si hay)."""
    from tests.test_ui_window import _FakeWindow

    controller = ApplicationController(core, speak=tts.speak if tts is not None else None)
    kwargs.setdefault("stt", None)
    window = JarvisWindow(controller, tts=tts, push_to_talk_key="f9", **kwargs)
    fake = _FakeWindow()
    window._window = fake
    window._loop = asyncio.get_running_loop()
    return window, fake


# --- run(): creación de ventana, bandeja y hotkey -----------------------------


class _Hook:
    def __init__(self) -> None:
        self.handlers: list[Any] = []

    def __iadd__(self, handler):
        self.handlers.append(handler)
        return self


class _CreatedWindow:
    def __init__(self) -> None:
        self.events = SimpleNamespace(loaded=_Hook(), closing=_Hook())


def _fake_webview(record: dict[str, Any]):
    def create_window(title, **kwargs):
        record["title"] = title
        record["kwargs"] = kwargs
        record["window"] = _CreatedWindow()
        return record["window"]

    def start(func, debug=False):
        record["start"] = (func, debug)

    return SimpleNamespace(create_window=create_window, start=start)


def test_run_creates_hidden_window_and_wires_tray_hotkey_and_backend(tmp_path, monkeypatch):
    record: dict[str, Any] = {}
    trays: list[Any] = []
    hotkeys: list[Any] = []

    class _Tray:
        def __init__(self, **kwargs) -> None:
            self.kwargs = kwargs
            self.detached = False
            trays.append(self)

        def run_detached(self) -> None:
            self.detached = True

    class _Hotkeys:
        def __init__(self, combo, callback) -> None:
            self.combo, self.callback, self.started = combo, callback, False
            hotkeys.append(self)

        def start(self) -> None:
            self.started = True

    monkeypatch.setattr(window_mod, "webview", _fake_webview(record))
    monkeypatch.setattr(window_mod, "JarvisTray", _Tray)
    monkeypatch.setattr(window_mod, "GlobalHotkeyListener", _Hotkeys)
    window, _ = _attached_window_with_core(_core(tmp_path), debug=True, global_hotkey="<ctrl>+j")

    window.run()

    assert record["title"] == "JARVIS"
    assert record["kwargs"]["hidden"] is True
    assert isinstance(record["kwargs"]["js_api"], _Api)
    assert record["kwargs"]["url"].endswith("index.html")
    created = record["window"]
    assert window._window is created
    assert created.events.loaded.handlers == [window._on_window_loaded]
    assert created.events.closing.handlers == [window._on_window_closing]
    assert window._tray is trays[0] and trays[0].detached is True
    # El callback "is_listening" de la bandeja refleja el estado real.
    assert trays[0].kwargs["is_listening"]() is False
    window._listening_enabled = True
    assert trays[0].kwargs["is_listening"]() is True
    assert window._hotkeys is hotkeys[0] and hotkeys[0].started is True
    assert hotkeys[0].combo == "<ctrl>+j"
    assert record["start"] == (window._start_backend, True)


def test_run_status_callback_of_tray_opens_status_panel(tmp_path, monkeypatch):
    record: dict[str, Any] = {}
    captured: dict[str, Any] = {}

    class _Tray:
        def __init__(self, **kwargs) -> None:
            captured.update(kwargs)

        def run_detached(self) -> None:
            pass

    monkeypatch.setattr(window_mod, "webview", _fake_webview(record))
    monkeypatch.setattr(window_mod, "JarvisTray", _Tray)
    monkeypatch.setattr(window_mod, "GlobalHotkeyListener", lambda *a: SimpleNamespace(start=lambda: None))
    window, _ = _attached_window_with_core(_core(tmp_path))
    window.run()
    fake = _FakeWebviewWindow()
    window._window = fake

    captured["on_show_status"]()

    assert fake.shown is True
    assert _pushes(fake, "showPanel") == ["status"]


def test_run_keeps_going_when_tray_and_hotkey_fail(tmp_path, monkeypatch):
    record: dict[str, Any] = {}

    def _broken_tray(**kwargs):
        raise RuntimeError("sin bandeja")

    class _BrokenHotkeys:
        def __init__(self, combo, callback) -> None:
            pass

        def start(self) -> None:
            raise OSError("hook bloqueado")

    monkeypatch.setattr(window_mod, "webview", _fake_webview(record))
    monkeypatch.setattr(window_mod, "JarvisTray", _broken_tray)
    monkeypatch.setattr(window_mod, "GlobalHotkeyListener", _BrokenHotkeys)
    window, _ = _attached_window_with_core(_core(tmp_path))

    window.run()

    assert window._tray is None
    assert window._hotkeys is None
    assert record["start"][0] == window._start_backend


# --- _start_backend: loop propio en el hilo de fondo ---------------------------


class _BlockingStt:
    """STT sin recorder: `listen()` espera para siempre (hasta cancelar)."""

    async def listen(self) -> str:
        await asyncio.Event().wait()
        return ""

    async def transcribe(self, audio) -> str:
        return ""


class _FakeAutomationEngine:
    def __init__(self) -> None:
        self.on_result = None
        self.ran = False

    async def run_forever(self) -> None:
        self.ran = True
        await asyncio.Event().wait()


def test_start_backend_attaches_confirmation_and_schedules_every_background_loop(tmp_path, monkeypatch):
    confirmation = GuiConfirmationProvider()
    engine = _FakeAutomationEngine()
    window, fake = _attached_window_with_core(
        _core(tmp_path),
        stt=_BlockingStt(),
        continuous_listener=_ScriptedListener([]),
        automation_engine=engine,
        confirmation=confirmation,
    )
    assert engine.on_result == window._handle_automation_result
    loops: list[asyncio.AbstractEventLoop] = []

    def _new_loop():
        loop = _REAL_NEW_EVENT_LOOP()
        # Corre una sola vuelta del loop y vuelve: evita bloquear el test.
        loop.call_soon(loop.stop)
        loops.append(loop)
        return loop

    monkeypatch.setattr(window_mod.asyncio, "new_event_loop", _new_loop)
    errors: list[BaseException] = []

    def _run() -> None:
        try:
            window._start_backend()
            loop = loops[0]
            for task in window._background_tasks:
                task.cancel()
            loop.run_until_complete(asyncio.gather(*window._background_tasks, return_exceptions=True))
            loop.close()
        except BaseException as exc:  # registrado para que el assert lo muestre
            errors.append(exc)

    thread = threading.Thread(target=_run)
    thread.start()
    thread.join(10)

    assert not errors
    assert window._loop is loops[0]
    assert confirmation._window is fake and confirmation._loop is loops[0]
    # controller.start + voice loop + wake word loop + motor de automatizaciones
    assert len(window._background_tasks) == 4
    assert engine.ran is True
    assert window._controller.get_state().state in (JarvisState.IDLE, JarvisState.LISTENING)


def test_start_backend_without_voice_or_automation_only_starts_the_controller(tmp_path, monkeypatch):
    window, _ = _attached_window_with_core(_core(tmp_path))
    loops: list[asyncio.AbstractEventLoop] = []

    def _new_loop():
        loop = _REAL_NEW_EVENT_LOOP()
        loop.call_soon(loop.stop)
        loops.append(loop)
        return loop

    monkeypatch.setattr(window_mod.asyncio, "new_event_loop", _new_loop)

    def _run() -> None:
        window._start_backend()
        loops[0].run_until_complete(asyncio.gather(*window._background_tasks, return_exceptions=True))
        loops[0].close()

    thread = threading.Thread(target=_run)
    thread.start()
    thread.join(10)

    assert len(window._background_tasks) == 1
    assert window._background_tasks[0].done()


# --- start_voice_loops: ramas sin STT / sin wake word ----------------------


def test_start_voice_loops_without_stt_schedules_nothing(tmp_path):
    window, fake = _attached_window_with_core(_core(tmp_path))
    fake_loop = _FakeLoop()
    window._loop = fake_loop

    window.start_voice_loops()

    assert fake_loop.tasks_created == []
    assert _pushes(fake, "voiceReady") == [{"voiceEnabled": False, "wakeWordEnabled": False}]


def test_start_voice_loops_with_stt_but_no_listener_schedules_only_push_to_talk(tmp_path):
    window, fake = _attached_window_with_core(_core(tmp_path), stt=_BlockingStt())
    fake_loop = _FakeLoop()
    window._loop = fake_loop

    window.start_voice_loops()

    assert [c.__name__ for c in fake_loop.tasks_created] == ["_voice_loop"]


# --- ventana nativa: rutas defensivas ----------------------------------------


class _ExplodingWebviewWindow(_FakeWebviewWindow):
    def hide(self) -> None:
        raise RuntimeError("hide falló")

    def destroy(self) -> None:
        raise RuntimeError("ya cerrada")

    def evaluate_js(self, script: str) -> Any:
        raise RuntimeError("ventana cerrada")


def test_on_window_loaded_runs_only_once(tmp_path):
    window, fake = _attached_window_with_core(_core(tmp_path))
    window._on_window_loaded()
    fake.calls.clear()

    window._on_window_loaded()

    assert fake.calls == []


def test_window_helpers_are_noops_without_a_native_window(tmp_path):
    window, _ = _attached_window_with_core(_core(tmp_path))
    window._window = None
    window._window_visible = True

    window._activate_window()
    assert window._window_visible is True  # no hay ventana que mostrar
    window._hide_window()
    assert window._window_visible is False
    window._push("state", {"name": "idle"})  # no debe fallar
    window._exit_from_tray()
    assert window._exiting is True


def test_hide_destroy_and_push_swallow_native_errors(tmp_path):
    window, _ = _attached_window_with_core(_core(tmp_path))
    window._window = _ExplodingWebviewWindow()
    window._window_visible = True

    window._hide_window()
    assert window._window_visible is False
    window._push("state", {"name": "idle"})
    window._exit_from_tray()
    assert window._exiting is True


def test_restart_does_not_exit_when_the_new_process_cannot_be_launched(tmp_path, monkeypatch):
    import subprocess

    def _boom(argv):
        raise OSError("no se pudo lanzar")

    monkeypatch.setattr(subprocess, "Popen", _boom)
    window, _ = _attached_window_with_core(_core(tmp_path))
    fake = _FakeWebviewWindow()
    window._window = fake

    window.restart()

    assert fake.destroyed is False
    assert window._exiting is False


# --- eventos -> UI -----------------------------------------------------------


def test_task_event_for_current_task_that_vanished_records_activity_without_task_push(tmp_path):
    runtime = SimpleNamespace(get_task=lambda task_id: None)
    window, fake = _attached_window_with_core(_core(tmp_path), agent_runtime=runtime)
    window._current_task_id = "t1"

    window._controller.events.publish(Event("task.started", {"task_id": "t1"}))

    assert _pushes(fake, "task") == []
    assert [a["task_id"] for a in window.get_recent_activity()] == ["t1"]


def test_mic_level_is_throttled_and_needs_a_loop(tmp_path):
    window, fake = _attached_window_with_core(_core(tmp_path))
    window._loop = None
    window._on_mic_level(0.1)
    assert _pushes(fake, "micLevel") == []

    window._loop = _FakeLoop()
    window._last_level_push = 0.0
    window._on_mic_level(0.1)
    window._on_mic_level(0.9)  # dentro de los 50ms: se descarta

    assert _pushes(fake, "micLevel") == [{"rms": pytest.approx(0.4)}]


def test_submit_text_and_quick_command_do_nothing_before_the_backend_starts(tmp_path):
    window, fake = _attached_window_with_core(_core(tmp_path))
    seen: list[Event] = []
    window._controller.events.subscribe("desktop.quick_command", seen.append)

    window.submit_text("hola")
    window.quick_command("hola")

    assert seen == []
    assert fake.calls == []


async def test_submit_text_sends_the_message_through_the_controller(tmp_path):
    window, fake = _attached_window(_core(tmp_path), stt=None, tts=None)

    window.submit_text("  hola  ")
    await asyncio.sleep(0.05)

    assert {"role": "user", "text": "hola"} in _pushes(fake, "message")
    assert {"role": "assistant", "text": "Hola, soy JARVIS."} in _pushes(fake, "message")


async def test_quick_command_publishes_event_and_sends_the_message(tmp_path):
    window, fake = _attached_window(_core(tmp_path), stt=None, tts=None)
    seen: list[Event] = []
    window._controller.events.subscribe("desktop.quick_command", seen.append)

    window.quick_command("abrí el bloc")
    await asyncio.sleep(0.05)

    assert [e.payload["text"] for e in seen] == ["abrí el bloc"]
    assert {"role": "user", "text": "abrí el bloc"} in _pushes(fake, "message")


# --- loop de voz push-to-talk ------------------------------------------------


@pytest.mark.parametrize("with_tts", [True, False])
async def test_push_to_talk_barge_in_interrupts_speech_before_recording(tmp_path, with_tts):
    recorder = _OneShotRecorder(_audio(0.1))
    tts = _StoppableTTS() if with_tts else None
    window, fake = _window_with(_core(tmp_path), tts=tts, stt=_SttWithRecorder(recorder, ""))
    controller = window._controller
    controller._state.transition(JarvisState.SPEAKING)
    interrupted: list[Event] = []
    controller.events.subscribe("speaking.interrupted", interrupted.append)

    with pytest.raises(_Stop):
        await window._voice_loop()

    assert len(interrupted) == 1
    if tts is not None:
        assert tts.stopped == 1
    # transcripción vacía: se avisa y se vuelve a IDLE, sin mensaje de usuario.
    assert {"stage": "transcription_empty"} in _pushes(fake, "voiceStage")
    assert _pushes(fake, "message") == []
    assert controller.get_state().state == JarvisState.IDLE


class _ListenStt:
    """STT sin recorder: usa `listen()` directo."""

    def __init__(self, transcripts: list[str]) -> None:
        self._transcripts = list(transcripts)

    async def listen(self) -> str:
        if not self._transcripts:
            raise _Stop
        return self._transcripts.pop(0)


async def test_voice_loop_without_recorder_uses_listen_and_survives_send_errors(tmp_path):
    window, fake = _window_with(_core(tmp_path, _FailingProvider()), stt=_ListenStt(["hola"]))

    with pytest.raises(_Stop):
        await window._voice_loop()

    mensajes = _pushes(fake, "message")
    assert {"role": "user", "text": "hola"} in mensajes
    assert any(m["role"] == "system" and "boom" in m["text"] for m in mensajes)
    # El error no mata el loop: la vuelta siguiente vuelve a escuchar.
    assert window._controller.get_state().state == JarvisState.LISTENING


# --- loop de escucha continua (micrófono manual) -----------------------------


async def test_wake_word_loop_waits_while_listening_is_disabled(tmp_path):
    window, _ = _window_with(_core(tmp_path), stt=_MapStt({}), continuous_listener=_ScriptedListener([]))

    async def _enable_later() -> None:
        await asyncio.sleep(0.05)
        window._listening_enabled = True

    enabler = asyncio.ensure_future(_enable_later())
    with pytest.raises(_Stop):
        await window._wake_word_loop()
    await enabler

    assert window._listening_enabled is True


@pytest.mark.parametrize("with_tts", [True, False])
async def test_wake_word_loop_retries_on_silence_and_barges_in_on_speech(tmp_path, with_tts):
    voz = _audio(0.3)
    tts = _StoppableTTS() if with_tts else None
    listener = _ScriptedListener([np.zeros(0, dtype=np.float32), voz])
    window, fake = _window_with(_core(tmp_path), tts=tts, stt=_MapStt({}), continuous_listener=listener)
    window._listening_enabled = True
    window._controller._state.transition(JarvisState.SPEAKING)
    interrupted: list[Event] = []
    window._controller.events.subscribe("speaking.interrupted", interrupted.append)

    with pytest.raises(_Stop):
        await window._wake_word_loop()

    assert len(interrupted) == 1
    if tts is not None:
        assert tts.stopped == 1
    stages = [p["stage"] for p in _pushes(fake, "voiceStage")]
    assert stages == ["transcribing", "transcription_empty"]
    assert _pushes(fake, "message") == []


async def test_wake_word_loop_greeting_followed_by_silence_sends_nothing(tmp_path):
    saludo = _audio(0.5)
    listener = _ScriptedListener([saludo, np.zeros(0, dtype=np.float32)])
    window, fake = _window_with(
        _core(tmp_path), stt=_MapStt({saludo.tobytes(): "Jarvis."}), continuous_listener=listener
    )
    window._listening_enabled = True

    with pytest.raises(_Stop):
        await window._wake_word_loop()

    assert _pushes(fake, "message") == []
    assert "transcription_ready" not in [p["stage"] for p in _pushes(fake, "voiceStage")]


async def test_wake_word_loop_routes_the_command_to_a_task_waiting_for_input(tmp_path):
    comando = _audio(0.7)
    provided: list[tuple[str, str]] = []
    runtime = SimpleNamespace(
        get_task=lambda task_id: SimpleNamespace(status=TaskStatus.WAITING_INPUT),
        provide_input=lambda task_id, text: provided.append((task_id, text)),
    )
    window, fake = _window_with(
        _core(tmp_path),
        stt=_MapStt({comando.tobytes(): "usá la rama main"}),
        continuous_listener=_ScriptedListener([comando]),
        agent_runtime=runtime,
    )
    window._listening_enabled = True
    window._current_task_id = "t9"

    with pytest.raises(_Stop):
        await window._wake_word_loop()
    await asyncio.sleep(0)

    assert provided == [("t9", "usá la rama main")]
    assert _pushes(fake, "message") == []  # no se manda al chat


async def test_wake_word_loop_survives_send_errors(tmp_path):
    comando = _audio(0.9)
    window, fake = _window_with(
        _core(tmp_path, _FailingProvider()),
        stt=_MapStt({comando.tobytes(): "qué hora es"}),
        continuous_listener=_ScriptedListener([comando]),
    )
    window._listening_enabled = True

    with pytest.raises(_Stop):
        await window._wake_word_loop()

    mensajes = _pushes(fake, "message")
    assert {"role": "user", "text": "qué hora es"} in mensajes
    assert any(m["role"] == "system" and "boom" in m["text"] for m in mensajes)


# --- tareas de agente por voz ----------------------------------------------


async def test_run_voice_task_stays_silent_when_the_task_is_cancelled(tmp_path):
    async def _cancelled(task):
        raise asyncio.CancelledError

    tts = _StoppableTTS()
    spoken: list[str] = []
    tts.speak = lambda text, on_word=None: spoken.append(text) or asyncio.sleep(0)  # type: ignore[method-assign]
    window, _ = _window_with(_core(tmp_path), tts=tts, agent_runtime=SimpleNamespace(run_task=_cancelled))

    assert await window._run_voice_task(Task(description="x")) is None
    assert spoken == []


async def test_run_voice_task_logs_and_swallows_announcement_errors(tmp_path):
    async def _done(task):
        task.status = TaskStatus.COMPLETED
        return task

    window, _ = _window_with(_core(tmp_path), agent_runtime=SimpleNamespace(run_task=_done))
    anunciados: list[str] = []

    async def _broken_speak(text):
        anunciados.append(text)
        raise RuntimeError("sin audio")

    window._controller.speak_only = _broken_speak  # type: ignore[method-assign]

    await window._run_voice_task(Task(description="x"))

    assert anunciados == ["Listo, la tarea se completó."]


def test_task_voice_summary_for_a_non_terminal_status():
    task = Task(description="x", status=TaskStatus.EXECUTING)
    assert JarvisWindow._task_voice_summary(task) == "La tarea quedó en un estado inesperado."


# --- explorador de archivos ----------------------------------------------


async def test_list_workspace_files_rejects_a_file_path(tmp_path):
    archivo = tmp_path / "nota.txt"
    archivo.write_text("x", encoding="utf-8")
    window, _ = _attached_window_with_core(_core(tmp_path), settings=_settings_with_log_dir(tmp_path))

    result = window.list_workspace_files(str(archivo))

    assert result["entries"] == []
    assert "no es una carpeta válida" in result["error"]


async def test_list_workspace_files_reports_unreadable_folders(tmp_path, monkeypatch):
    window, _ = _attached_window_with_core(_core(tmp_path), settings=_settings_with_log_dir(tmp_path))

    def _denied(self):
        raise PermissionError("acceso denegado")

    monkeypatch.setattr(Path, "iterdir", _denied)

    result = window.list_workspace_files("")

    assert result == {"path": str(tmp_path.resolve()), "entries": [], "error": "acceso denegado"}


# --- automatizaciones / opencode ------------------------------------------


async def test_automation_result_is_shown_even_if_speaking_it_fails(tmp_path):
    window, fake = _window_with(_core(tmp_path))

    async def _broken(text):
        raise RuntimeError("sin audio")

    window._controller.speak_only = _broken  # type: ignore[method-assign]

    await window._handle_automation_result(Automation(name="Resumen", trigger="", prompt=""), "hecho")

    assert _pushes(fake, "message") == [{"role": "automation", "text": "hecho", "name": "Resumen"}]


def test_opencode_terminal_status_without_loop_notifies_but_does_not_speak(tmp_path):
    window, fake = _attached_window_with_core(_core(tmp_path))
    window._loop = None

    window._controller.events.publish(
        Event("opencode.session_status", {"status": "failed", "session_id": "oc1", "task": "t", "error": "exit 1"})
    )

    [msg] = _pushes(fake, "message")
    assert msg["name"] == "opencode" and "falló" in msg["text"] and "exit 1" in msg["text"]


async def test_speak_opencode_result_swallows_tts_errors(tmp_path):
    window, _ = _window_with(_core(tmp_path))
    calls: list[str] = []

    async def _broken(text):
        calls.append(text)
        raise RuntimeError("sin audio")

    window._controller.speak_only = _broken  # type: ignore[method-assign]

    await window._speak_opencode_result("listo")

    assert calls == ["listo"]


# --- métricas de hardware -----------------------------------------------------


def test_hardware_metrics_compute_network_throughput_between_samples(tmp_path, monkeypatch):
    clock = iter([10.0, 12.0, 12.0])
    counters = iter([
        SimpleNamespace(bytes_sent=1000, bytes_recv=1048),
        SimpleNamespace(bytes_sent=2048 + 1000, bytes_recv=2048 + 1048),
        SimpleNamespace(bytes_sent=9999, bytes_recv=0),
    ])
    monkeypatch.setattr(window_mod, "time", SimpleNamespace(monotonic=lambda: next(clock)))
    monkeypatch.setattr(
        window_mod,
        "psutil",
        SimpleNamespace(
            cpu_percent=lambda interval=None: 12.5,
            virtual_memory=lambda: SimpleNamespace(percent=40.0),
            net_io_counters=lambda: next(counters),
        ),
    )
    window, _ = _attached_window_with_core(_core(tmp_path))

    first = window.get_hardware_metrics()
    second = window.get_hardware_metrics()
    third = window.get_hardware_metrics()  # mismo instante: no divide por cero

    assert first == {"cpu_percent": 12.5, "ram_percent": 40.0, "gpu_percent": None, "net_kbps": None}
    assert second["net_kbps"] == 2.0  # 4096 bytes en 2 s = 2 KB/s
    assert third["net_kbps"] is None


def test_network_sample_degrades_to_none_when_psutil_fails(tmp_path, monkeypatch):
    def _broken():
        raise OSError("sin permisos")

    monkeypatch.setattr(window_mod, "psutil", SimpleNamespace(net_io_counters=_broken))
    window, _ = _attached_window_with_core(_core(tmp_path))

    assert window._sample_network_kbps() is None
    assert window._net_sample is None


# --- memoria y automatizaciones del vault ---------------------------------


def test_memory_summary_and_automations_read_the_real_vault(tmp_path):
    vault = ObsidianVault(tmp_path / "vault")
    save_automation(vault, Automation(name="Resumen", trigger="daily@08:00", prompt="resumí", enabled=False))
    window, _ = _attached_window_with_core(_core(tmp_path), vault=vault)

    summary = window.get_memory_summary()
    automations = window.get_automations()

    assert set(summary) == set(CATEGORIES)
    assert summary["Automatizaciones"] == ["Automatizaciones/Resumen"]
    assert automations == [{"name": "Resumen", "trigger": "daily@08:00", "enabled": False, "last_run": None}]


class _ToggleTool(Tool):
    name = "activar_desactivar_automatizacion"
    description = "x"
    risk_level = RiskLevel.LOW
    input_schema = {"type": "object", "properties": {}}

    def __init__(self, ok: bool) -> None:
        self.ok = ok
        self.calls: list[dict] = []

    async def execute(self, **kwargs):
        self.calls.append(kwargs)
        if self.ok:
            return ToolResult(success=True, output="Automatización desactivada.")
        return ToolResult(success=False, error="No existe esa automatización.")


@pytest.mark.parametrize("ok,expected", [(True, "Automatización desactivada."), (False, "No existe esa automatización.")])
async def test_toggle_automation_delegates_to_the_tool(tmp_path, ok, expected):
    tool = _ToggleTool(ok)
    init_db(tmp_path / "jarvis.db")
    core = JarvisCore(_StubProvider(), ConversationContext(tmp_path / "jarvis.db"), tools={tool.name: tool})
    window, _ = _attached_window_with_core(core)

    assert await window.toggle_automation("Resumen", False) == expected
    assert tool.calls == [{"nombre": "Resumen", "habilitada": False}]


# --- ui_state.json -----------------------------------------------------------


def test_corrupt_ui_state_is_ignored(tmp_path):
    settings = _settings_with_log_dir(tmp_path)
    (settings.log_dir.parent / "ui_state.json").write_text("{no es json", encoding="utf-8")
    window, _ = _attached_window_with_core(_core(tmp_path), settings=settings)

    assert window._ui_state() == {}


def test_mark_autostart_prompted_without_settings_writes_nothing(tmp_path):
    window, _ = _attached_window_with_core(_core(tmp_path))

    window.mark_autostart_prompted()

    assert not (tmp_path / "ui_state.json").exists()


def test_mark_autostart_prompted_survives_an_unwritable_state_file(tmp_path):
    settings = _settings_with_log_dir(tmp_path)
    # Un directorio en lugar del archivo: ni se puede leer ni escribir.
    (settings.log_dir.parent / "ui_state.json").mkdir()
    window, _ = _attached_window_with_core(_core(tmp_path), settings=settings)

    window.mark_autostart_prompted()

    assert (settings.log_dir.parent / "ui_state.json").is_dir()
    assert window._ui_state() == {}


# --- OpenCode ----------------------------------------------------------------


class _FailingStartManager(_FakeOpenCodeManager):
    def start_session(self, session_id: str, loop) -> bool:
        self._sessions[session_id].error = "opencode no está instalado"
        return False


async def test_oc_start_session_reports_start_failure(tmp_path):
    window, _ = _attached_window(_core(tmp_path), stt=None, tts=None, opencode_manager=_FailingStartManager())

    result = window.oc_start_session(str(tmp_path), "arreglá los tests")

    assert result == {"success": False, "error": "opencode no está instalado", "session_id": "oc_win0001"}


def test_oc_get_log_delegates_to_the_manager(tmp_path):
    window, _ = _attached_window_with_core(_core(tmp_path), opencode_manager=_FakeOpenCodeManager())

    assert window.oc_get_log("oc_win0001", tail=5) == "log de prueba"


class _DialogWindow(_FakeWebviewWindow):
    def __init__(self, result: Any) -> None:
        super().__init__()
        self.result = result
        self.dialog_args: list[tuple] = []

    def create_file_dialog(self, dialog_type, allow_multiple=False):
        self.dialog_args.append((dialog_type, allow_multiple))
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


@pytest.mark.parametrize(
    "result,expected",
    [
        (("C:/proyectos/app",), "C:/proyectos/app"),
        ([Path("proyecto")], "proyecto"),
        (None, None),
        ((), None),
        (RuntimeError("diálogo roto"), None),
    ],
)
def test_oc_browse_folder_returns_the_chosen_folder(tmp_path, result, expected):
    window, _ = _attached_window_with_core(_core(tmp_path))
    dialog = _DialogWindow(result)
    window._window = dialog

    assert window.oc_browse_folder() == expected
    assert dialog.dialog_args[0][1] is False


def test_oc_browse_folder_without_window_returns_none(tmp_path):
    window, _ = _attached_window_with_core(_core(tmp_path))
    window._window = None

    assert window.oc_browse_folder() is None
