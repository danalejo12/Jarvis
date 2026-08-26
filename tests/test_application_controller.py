from __future__ import annotations

from typing import Any

import pytest

from app.ai.context import ConversationContext
from app.ai.jarvis_core import JarvisCore
from app.application.controller import ApplicationController
from app.application.events import Event
from app.application.state import JarvisState
from app.database.db import init_db
from app.interfaces.llm_provider import LLMProvider, LLMResponse, Message


class _StubProvider(LLMProvider):
    def __init__(self, text: str = "Hola, soy JARVIS.") -> None:
        self._text = text

    async def generate(self, messages: list[Message], tools: list[dict[str, Any]] | None = None) -> LLMResponse:
        return LLMResponse(content=self._text)


class _FailingProvider(LLMProvider):
    async def generate(self, messages: list[Message], tools: list[dict[str, Any]] | None = None) -> LLMResponse:
        raise RuntimeError("boom")


def _core(tmp_path, provider: LLMProvider | None = None) -> JarvisCore:
    db_path = tmp_path / "jarvis.db"
    init_db(db_path)
    context = ConversationContext(db_path)
    return JarvisCore(provider or _StubProvider(), context)


def _listen(controller: ApplicationController, *event_types: str) -> list[Event]:
    seen: list[Event] = []
    for event_type in event_types:
        controller.events.subscribe(event_type, seen.append)
    return seen


async def test_send_message_publishes_user_and_assistant_events_and_returns_to_idle(tmp_path):
    controller = ApplicationController(_core(tmp_path))
    seen = _listen(controller, "message.user", "message.assistant", "state.changed")

    reply = await controller.send_message("Hola")

    assert reply == "Hola, soy JARVIS."
    assert [e.payload["text"] for e in seen if e.type == "message.user"] == ["Hola"]
    assert [e.payload["text"] for e in seen if e.type == "message.assistant"] == ["Hola, soy JARVIS."]
    assert controller.get_state().state == JarvisState.IDLE


async def test_send_message_transitions_through_thinking_state(tmp_path):
    controller = ApplicationController(_core(tmp_path))
    states: list[JarvisState] = []
    controller.events.subscribe("state.changed", lambda e: states.append(e.payload["status"].state))

    await controller.send_message("Hola")

    assert JarvisState.THINKING in states
    assert states[-1] == JarvisState.IDLE


async def test_send_message_on_provider_error_publishes_error_event_and_reraises(tmp_path):
    controller = ApplicationController(_core(tmp_path, _FailingProvider()))
    seen = _listen(controller, "error.occurred", "message.system")

    with pytest.raises(RuntimeError):
        await controller.send_message("Hola")

    assert controller.get_state().state == JarvisState.ERROR
    assert any("boom" in e.payload.get("error", "") for e in seen if e.type == "error.occurred")
    assert any("boom" in e.payload.get("text", "") for e in seen if e.type == "message.system")


async def test_send_message_with_speak_true_calls_injected_speak_and_publishes_words(tmp_path):
    spoken: list[str] = []
    words: list[str] = []

    async def fake_speak(text: str, on_word) -> None:
        spoken.append(text)
        if on_word is not None:
            on_word("Hola")
            on_word("mundo")

    controller = ApplicationController(_core(tmp_path), speak=fake_speak)
    seen = _listen(controller, "speaking.word", "speaking.finished", "state.changed")

    await controller.send_message("Hola", speak=True)

    assert spoken == ["Hola, soy JARVIS."]
    assert [e.payload["word"] for e in seen if e.type == "speaking.word"] == ["Hola", "mundo"]
    assert any(e.type == "speaking.finished" for e in seen)
    speaking_seen = any(e.payload["status"].state == JarvisState.SPEAKING for e in seen if e.type == "state.changed")
    assert speaking_seen


async def test_send_message_without_speak_never_calls_speak_fn(tmp_path):
    calls: list[str] = []

    async def fake_speak(text: str, on_word) -> None:
        calls.append(text)

    controller = ApplicationController(_core(tmp_path), speak=fake_speak)

    await controller.send_message("Hola", speak=False)

    assert calls == []


async def test_send_message_speak_failure_does_not_break_the_turn(tmp_path):
    async def failing_speak(text: str, on_word) -> None:
        raise RuntimeError("audio device error")

    controller = ApplicationController(_core(tmp_path), speak=failing_speak)
    seen = _listen(controller, "speaking.failed")

    reply = await controller.send_message("Hola", speak=True)

    assert reply == "Hola, soy JARVIS."
    assert any(e.type == "speaking.failed" for e in seen)
    assert controller.get_state().state == JarvisState.IDLE


async def test_start_listening_and_stop_listening_transition_state(tmp_path):
    controller = ApplicationController(_core(tmp_path))

    await controller.start_listening()
    assert controller.get_state().state == JarvisState.LISTENING

    await controller.stop_listening()
    assert controller.get_state().state == JarvisState.IDLE


async def test_start_and_stop_publish_jarvis_lifecycle_events(tmp_path):
    controller = ApplicationController(_core(tmp_path))
    seen = _listen(controller, "jarvis.started", "jarvis.stopped")

    await controller.start()
    await controller.stop()

    assert any(e.type == "jarvis.started" for e in seen)
    assert any(e.type == "jarvis.stopped" for e in seen)
    assert controller.get_state().state == JarvisState.OFFLINE


def test_toggle_listening_mode_delegates_to_injected_hook(tmp_path):
    controller = ApplicationController(_core(tmp_path))
    calls: list[bool | None] = []
    controller.on_toggle_listening_mode = calls.append

    controller.toggle_listening_mode(True)

    assert calls == [True]


def test_toggle_listening_mode_without_hook_does_not_raise(tmp_path):
    controller = ApplicationController(_core(tmp_path))

    controller.toggle_listening_mode()  # no debe lanzar sin hook registrado


def test_open_window_delegates_to_injected_hook(tmp_path):
    controller = ApplicationController(_core(tmp_path))
    calls: list[None] = []
    controller.on_open_window = lambda: calls.append(None)

    controller.open_window()

    assert calls == [None]


def test_get_provider_status_delegates_to_injected_callable(tmp_path):
    controller = ApplicationController(_core(tmp_path), provider_status=lambda: [{"id": "google"}])

    assert controller.get_provider_status() == [{"id": "google"}]


# --- sub-estados de voz (Fase G) --------------------------------------------


def test_report_audio_detected_publishes_a_real_event(tmp_path):
    controller = ApplicationController(_core(tmp_path))
    seen = _listen(controller, "voice.audio_detected")

    controller.report_audio_detected()

    assert len(seen) == 1


def test_report_transcribing_publishes_a_real_event(tmp_path):
    controller = ApplicationController(_core(tmp_path))
    seen = _listen(controller, "voice.transcribing")

    controller.report_transcribing()

    assert len(seen) == 1


def test_report_transcription_empty_publishes_a_real_event(tmp_path):
    controller = ApplicationController(_core(tmp_path))
    seen = _listen(controller, "voice.transcription_empty")

    controller.report_transcription_empty()

    assert len(seen) == 1


def test_report_transcription_empty_never_touches_the_core_or_conversation(tmp_path):
    core = _core(tmp_path)
    controller = ApplicationController(core)

    controller.report_transcription_empty()  # no debe llamar a core.think() ni tocar el estado

    assert controller.get_state().state == JarvisState.IDLE


def test_report_transcription_ready_publishes_the_real_text(tmp_path):
    controller = ApplicationController(_core(tmp_path))
    seen = _listen(controller, "voice.transcription_ready")

    controller.report_transcription_ready("hola jarvis")

    assert seen[0].payload["text"] == "hola jarvis"


# --- ciclo de vida de escritorio (Fase E) -----------------------------------


def test_show_window_delegates_to_hook_and_publishes_event(tmp_path):
    controller = ApplicationController(_core(tmp_path))
    seen = _listen(controller, "desktop.window_shown")
    calls: list[None] = []
    controller.on_show_window = lambda: calls.append(None)

    controller.show_window()

    assert calls == [None]
    assert len(seen) == 1


def test_show_window_without_hook_does_not_raise(tmp_path):
    controller = ApplicationController(_core(tmp_path))

    controller.show_window()  # no debe lanzar sin hook registrado


def test_hide_window_delegates_to_hook_and_publishes_event(tmp_path):
    controller = ApplicationController(_core(tmp_path))
    seen = _listen(controller, "desktop.window_hidden")
    calls: list[None] = []
    controller.on_hide_window = lambda: calls.append(None)

    controller.hide_window()

    assert calls == [None]
    assert len(seen) == 1


def test_toggle_window_delegates_to_hook(tmp_path):
    controller = ApplicationController(_core(tmp_path))
    calls: list[None] = []
    controller.on_toggle_window = lambda: calls.append(None)

    controller.toggle_window()

    assert calls == [None]


def test_focus_window_delegates_to_hook(tmp_path):
    controller = ApplicationController(_core(tmp_path))
    calls: list[None] = []
    controller.on_focus_window = lambda: calls.append(None)

    controller.focus_window()

    assert calls == [None]


def test_open_settings_delegates_to_hook(tmp_path):
    controller = ApplicationController(_core(tmp_path))
    calls: list[None] = []
    controller.on_open_settings = lambda: calls.append(None)

    controller.open_settings()

    assert calls == [None]


def test_new_chat_clears_the_core_and_publishes_system_message(tmp_path):
    core = _core(tmp_path)
    controller = ApplicationController(core)
    seen = _listen(controller, "message.system")
    calls: list[None] = []
    controller.on_new_chat = lambda: calls.append(None)

    controller.new_chat()

    assert calls == [None]
    assert len(seen) == 1
    assert "Nueva conversación" in seen[0].payload["text"]


def test_new_chat_without_hook_still_clears_the_core(tmp_path):
    core = _core(tmp_path)
    controller = ApplicationController(core)

    controller.new_chat()  # no debe lanzar sin hook registrado — igual limpia el core


def test_start_task_without_hook_reports_unavailable(tmp_path):
    controller = ApplicationController(_core(tmp_path))

    result = controller.start_task("hacer algo")

    assert "error" in result


def test_start_task_delegates_to_hook(tmp_path):
    controller = ApplicationController(_core(tmp_path))
    controller.on_start_task = lambda description: {"task_id": "t-1", "description": description}

    result = controller.start_task("hacer algo")

    assert result == {"task_id": "t-1", "description": "hacer algo"}


def test_cancel_task_without_hook_returns_false(tmp_path):
    controller = ApplicationController(_core(tmp_path))

    assert controller.cancel_task() is False


def test_cancel_task_delegates_to_hook(tmp_path):
    controller = ApplicationController(_core(tmp_path))
    controller.on_cancel_task = lambda: True

    assert controller.cancel_task() is True


def test_get_current_task_without_hook_returns_none(tmp_path):
    controller = ApplicationController(_core(tmp_path))

    assert controller.get_current_task() is None


def test_get_current_task_delegates_to_hook(tmp_path):
    controller = ApplicationController(_core(tmp_path))
    controller.on_get_current_task = lambda: {"task_id": "t-1"}

    assert controller.get_current_task() == {"task_id": "t-1"}


def test_restart_delegates_to_hook(tmp_path):
    controller = ApplicationController(_core(tmp_path))
    calls: list[None] = []
    controller.on_restart = lambda: calls.append(None)

    controller.restart()

    assert calls == [None]


def test_restart_without_hook_does_not_raise(tmp_path):
    controller = ApplicationController(_core(tmp_path))

    controller.restart()  # no debe lanzar sin hook registrado


def test_get_provider_status_without_callable_returns_empty(tmp_path):
    controller = ApplicationController(_core(tmp_path))

    assert controller.get_provider_status() == []


class _FakeConfirmation:
    def __init__(self) -> None:
        self.resolved: tuple[str, bool] | None = None

    def resolve(self, request_id: str, answer: bool) -> None:
        self.resolved = (request_id, answer)


def test_confirm_action_resolves_true(tmp_path):
    confirmation = _FakeConfirmation()
    controller = ApplicationController(_core(tmp_path), confirmation=confirmation)

    controller.confirm_action("req-1")

    assert confirmation.resolved == ("req-1", True)


def test_cancel_action_resolves_false(tmp_path):
    confirmation = _FakeConfirmation()
    controller = ApplicationController(_core(tmp_path), confirmation=confirmation)

    controller.cancel_action("req-1")

    assert confirmation.resolved == ("req-1", False)


def test_confirm_action_without_confirmation_provider_does_not_raise(tmp_path):
    controller = ApplicationController(_core(tmp_path))

    controller.confirm_action("req-1")  # no debe lanzar


# --- tool_start / tool_finished -> eventos (integración con JarvisCore) -----


async def test_tool_start_publishes_tool_started_event_and_executing_state(tmp_path):
    from app.interfaces.llm_provider import ToolCall
    from app.interfaces.tool import RiskLevel, Tool, ToolResult

    class _EchoTool(Tool):
        name = "echo"
        description = "d"
        risk_level = RiskLevel.SAFE
        input_schema = {"type": "object", "properties": {}}

        async def execute(self, **kwargs: Any) -> ToolResult:
            return ToolResult(success=True, output="ok")

    provider = _StubProvider()

    class _ToolCallingProvider(LLMProvider):
        def __init__(self) -> None:
            self._calls = 0

        async def generate(self, messages, tools=None) -> LLMResponse:
            self._calls += 1
            if self._calls == 1:
                return LLMResponse(content="", tool_calls=[ToolCall(id="c1", name="echo", input={})])
            return LLMResponse(content="listo")

    core = _core(tmp_path, _ToolCallingProvider())
    core = JarvisCore(core.provider, core._context, tools={"echo": _EchoTool()})
    controller = ApplicationController(core)
    seen = _listen(controller, "tool.started", "tool.finished", "state.changed")

    await controller.send_message("usa echo")

    assert any(e.type == "tool.started" and e.payload["tool"] == "echo" for e in seen)
    assert any(e.type == "tool.finished" and e.payload["tool"] == "echo" and e.payload["success"] is True for e in seen)
    executing_seen = any(
        e.payload["status"].state == JarvisState.EXECUTING_TOOL for e in seen if e.type == "state.changed"
    )
    assert executing_seen


async def test_vision_tool_publishes_vision_events_and_state(tmp_path):
    from app.interfaces.llm_provider import ToolCall
    from app.interfaces.tool import RiskLevel, Tool, ToolResult

    class _VisionTool(Tool):
        name = "analizar_pantalla"
        description = "d"
        risk_level = RiskLevel.MEDIUM
        input_schema = {"type": "object", "properties": {}}

        async def execute(self, **kwargs: Any) -> ToolResult:
            return ToolResult(success=True, output="veo algo")

    class _ToolCallingProvider(LLMProvider):
        def __init__(self) -> None:
            self._calls = 0

        async def generate(self, messages, tools=None) -> LLMResponse:
            self._calls += 1
            if self._calls == 1:
                return LLMResponse(content="", tool_calls=[ToolCall(id="c1", name="analizar_pantalla", input={})])
            return LLMResponse(content="listo")

    base_core = _core(tmp_path)
    core = JarvisCore(_ToolCallingProvider(), base_core._context, tools={"analizar_pantalla": _VisionTool()})
    controller = ApplicationController(core)
    seen = _listen(controller, "vision.started", "vision.finished", "state.changed")

    await controller.send_message("que hay en pantalla")

    assert any(e.type == "vision.started" for e in seen)
    assert any(e.type == "vision.finished" and e.payload["success"] is True for e in seen)
    vision_seen = any(e.payload["status"].state == JarvisState.VISION for e in seen if e.type == "state.changed")
    assert vision_seen


async def test_speak_only_speaks_without_calling_core_think(tmp_path):
    class _ExplodingProvider(LLMProvider):
        async def generate(self, messages, tools=None) -> LLMResponse:
            raise AssertionError("speak_only no debe llamar a core.think()")

    spoken: list[str] = []

    async def fake_speak(text: str, on_word) -> None:
        spoken.append(text)

    controller = ApplicationController(_core(tmp_path, _ExplodingProvider()), speak=fake_speak)
    seen = _listen(controller, "state.changed")

    await controller.speak_only("Hola, te escucho.")

    assert spoken == ["Hola, te escucho."]
    assert controller.get_state().state == JarvisState.IDLE
    speaking_seen = any(e.payload["status"].state == JarvisState.SPEAKING for e in seen)
    assert speaking_seen


async def test_speak_only_without_speak_fn_does_nothing(tmp_path):
    controller = ApplicationController(_core(tmp_path))

    await controller.speak_only("Hola")  # no debe lanzar sin speak configurado


def test_constructing_controller_wires_core_on_tool_hooks(tmp_path):
    core = _core(tmp_path)
    controller = ApplicationController(core)

    assert core.on_tool_start == controller._on_tool_start
    assert core.on_tool_finished == controller._on_tool_finished
