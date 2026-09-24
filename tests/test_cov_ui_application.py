"""Cobertura de ramas de ApplicationController, StateMachine, EventBus y
GuiConfirmationProvider que la suite existente no ejercitaba."""
from __future__ import annotations

import asyncio

import pytest

from app.application.controller import ApplicationController
from app.application.events import Event, EventBus
from app.application.state import JarvisState, StateMachine
from app.ui.gui_confirmation import GuiConfirmationProvider
from tests.test_application_controller import _core, _listen


# --- EventBus -----------------------------------------------------------------


def test_event_bus_unsubscribe_stops_delivery_and_ignores_unknown_callbacks():
    bus = EventBus()
    seen: list[str] = []
    callback = lambda e: seen.append(e.type)  # noqa: E731
    bus.subscribe("a", callback)

    bus.publish(Event("a"))
    bus.unsubscribe("a", callback)
    bus.unsubscribe("a", callback)  # ya no está: no debe fallar
    bus.unsubscribe("nunca-suscrito", callback)
    bus.publish(Event("a"))

    assert seen == ["a"]


def test_event_bus_wildcard_receives_every_event_after_specific_subscribers():
    bus = EventBus()
    order: list[str] = []
    bus.subscribe("*", lambda e: order.append(f"*:{e.type}"))
    bus.subscribe("x", lambda e: order.append(f"x:{e.type}"))

    bus.publish(Event("x"))
    bus.publish(Event("y"))

    assert order == ["x:x", "*:x", "*:y"]


# --- StateMachine -------------------------------------------------------------


def test_state_machine_rejects_invalid_transition_and_keeps_state():
    machine = StateMachine()
    with pytest.raises(ValueError, match="Transicion invalida"):
        machine.transition(JarvisState.EXECUTING_TOOL)
    assert machine.status.state == JarvisState.IDLE


def test_state_machine_error_is_always_reachable_and_same_state_is_a_noop_transition():
    machine = StateMachine()
    machine.transition(JarvisState.OFFLINE)
    status = machine.transition(JarvisState.ERROR, error="x")
    assert status.state == JarvisState.ERROR
    assert status.metadata == {"error": "x"}
    again = machine.transition(JarvisState.ERROR, error="y")
    assert again.metadata == {"error": "y"}


# --- ApplicationController: hooks opcionales sin registrar ----------------------


def test_desktop_hooks_are_noops_without_registered_callbacks(tmp_path):
    controller = ApplicationController(_core(tmp_path))
    seen = _listen(controller, "desktop.window_shown", "desktop.window_hidden")

    controller.open_window()
    controller.hide_window()
    controller.toggle_window()
    controller.focus_window()
    controller.open_settings()
    controller.cancel_action("req-sin-confirmation")

    # hide_window publica igual aunque no haya ventana registrada
    assert [e.type for e in seen] == ["desktop.window_hidden"]


def test_desktop_hooks_invoke_registered_callbacks(tmp_path):
    controller = ApplicationController(_core(tmp_path))
    calls: list[str] = []
    controller.on_open_window = lambda: calls.append("open")
    controller.on_hide_window = lambda: calls.append("hide")
    controller.on_toggle_window = lambda: calls.append("toggle")
    controller.on_focus_window = lambda: calls.append("focus")
    controller.on_open_settings = lambda: calls.append("settings")

    controller.open_window()
    controller.hide_window()
    controller.toggle_window()
    controller.focus_window()
    controller.open_settings()

    assert calls == ["open", "hide", "toggle", "focus", "settings"]


async def test_speak_only_publishes_speaking_failed_and_returns_to_idle_when_tts_raises(tmp_path):
    async def _broken_speak(text, on_word):
        raise RuntimeError("sin audio")

    controller = ApplicationController(_core(tmp_path), speak=_broken_speak)
    seen = _listen(controller, "speaking.started", "speaking.failed", "speaking.finished")

    await controller.speak_only("hola")

    assert [e.type for e in seen] == ["speaking.started", "speaking.failed", "speaking.finished"]
    assert controller.get_state().state == JarvisState.IDLE


async def test_barge_in_is_a_noop_when_not_speaking(tmp_path):
    controller = ApplicationController(_core(tmp_path))
    seen = _listen(controller, "speaking.interrupted")

    assert await controller.barge_in() is False
    assert seen == []
    assert controller.get_state().state == JarvisState.IDLE


async def test_barge_in_while_speaking_transitions_to_interrupted(tmp_path):
    controller = ApplicationController(_core(tmp_path))
    results: list[bool] = []

    async def _speak(text, on_word):
        # El usuario habla mientras JARVIS habla.
        results.append(await controller.barge_in())

    controller._speak = _speak
    seen = _listen(controller, "speaking.interrupted")

    await controller.speak_only("un texto largo")

    assert results == [True]
    assert [e.type for e in seen] == ["speaking.interrupted"]
    # INTERRUPTED -> IDLE es válido: speak_only termina limpio.
    assert controller.get_state().state == JarvisState.IDLE


# --- GuiConfirmationProvider --------------------------------------------------


class _Win:
    def __init__(self) -> None:
        self.scripts: list[str] = []

    def evaluate_js(self, script: str) -> None:
        self.scripts.append(script)


async def test_double_resolve_of_the_same_request_keeps_the_first_answer():
    provider = GuiConfirmationProvider()
    win = _Win()
    provider.attach(win, asyncio.get_running_loop())

    pending = asyncio.ensure_future(provider.confirm("¿Borrar?"))
    await asyncio.sleep(0)
    request_id = next(iter(provider._pending))

    # Doble click: ambas respuestas llegan antes de que el loop procese la primera.
    provider.resolve(request_id, True)
    provider.resolve(request_id, False)

    assert await pending is True
    assert provider._pending == {}
