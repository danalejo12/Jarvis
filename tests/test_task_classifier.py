from __future__ import annotations

from app.ai.routing.task_types import TaskType, classify_task, classify_task_from_messages
from app.interfaces.llm_provider import Message, ToolResult


def test_classify_coding_keyword():
    assert classify_task("hay un bug en esta función de Python") == TaskType.CODING


def test_classify_reasoning_keyword():
    assert classify_task("analizá las ventajas y desventajas de esto") == TaskType.REASONING


def test_classify_summarization_keyword():
    assert classify_task("resumí este documento en pocas palabras") == TaskType.SUMMARIZATION


def test_classify_agentic_keyword():
    assert classify_task("creá una automatización para todos los días") == TaskType.AGENTIC


def test_classify_vision_when_has_image_regardless_of_text():
    assert classify_task("hola", has_image=True) == TaskType.VISION


def test_classify_long_context_for_long_input():
    texto_largo = "palabra " * 1000
    assert classify_task(texto_largo) == TaskType.LONG_CONTEXT


def test_classify_fast_response_for_very_short_input():
    assert classify_task("hola") == TaskType.FAST_RESPONSE


def test_classify_tool_use_when_tools_available_and_no_other_signal():
    assert classify_task("decime cuanta memoria RAM tengo usada ahora", tools_available=True) == TaskType.TOOL_USE


def test_classify_general_when_no_signal_and_no_tools():
    assert classify_task("decime cuanta memoria RAM tengo usada ahora", tools_available=False) == TaskType.GENERAL


def test_classify_task_from_messages_uses_last_user_message():
    messages = [
        Message(role="user", content="hola"),
        Message(role="assistant", content="hola, soy JARVIS"),
        Message(role="user", content="tengo un bug en mi código"),
    ]
    assert classify_task_from_messages(messages) == TaskType.CODING


def test_classify_task_from_messages_skips_tool_results_messages():
    messages = [
        Message(role="user", content="tengo un bug en mi código"),
        Message(role="assistant", content=""),
        Message(role="user", tool_results=[ToolResult(tool_call_id="1", content="ok")]),
    ]
    assert classify_task_from_messages(messages) == TaskType.CODING


def test_classify_task_from_messages_returns_general_when_no_user_message():
    assert classify_task_from_messages([]) == TaskType.GENERAL


def test_classify_task_from_messages_detects_vision_by_image_regardless_of_text():
    # Un mensaje con imagen es VISION aunque el texto no tenga ninguna
    # palabra clave de las otras categorías (ni falta que hace: la
    # presencia real de una imagen es una señal más confiable que adivinar
    # por texto).
    messages = [Message(role="user", content="mirá esto", images=[b"png-bytes"])]
    assert classify_task_from_messages(messages) == TaskType.VISION


def test_classify_task_from_messages_detects_vision_even_with_empty_text():
    messages = [Message(role="user", content="", images=[b"png-bytes"])]
    assert classify_task_from_messages(messages) == TaskType.VISION
