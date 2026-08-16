from __future__ import annotations

from app.ai.conversation_validator import sanitize_messages, validate_messages
from app.interfaces.llm_provider import Message, ToolCall, ToolResult

_CALL = ToolCall(id="call_1", name="info_sistema", input={})
_RESULT = ToolResult(tool_call_id="call_1", content="ok")


def _user(text: str) -> Message:
    return Message(role="user", content=text)


def _assistant(text: str = "", tool_calls: list[ToolCall] | None = None) -> Message:
    return Message(role="assistant", content=text, tool_calls=tool_calls or [])


def _tool_results(results: list[ToolResult]) -> Message:
    return Message(role="user", tool_results=results)


# --- sanitize_messages ------------------------------------------------------


def test_sanitize_leaves_empty_history_unchanged():
    assert sanitize_messages([]) == []


def test_sanitize_leaves_a_valid_history_unchanged():
    messages = [_user("hola"), _assistant("hola, soy JARVIS")]
    assert sanitize_messages(messages) == messages


def test_sanitize_leaves_a_valid_tool_pair_unchanged():
    messages = [
        _user("dime la hora"),
        _assistant("", tool_calls=[_CALL]),
        _tool_results([_RESULT]),
        _assistant("son las 5"),
    ]
    assert sanitize_messages(messages) == messages


def test_sanitize_drops_a_leading_orphaned_tool_result():
    # Simula lo que deja un truncamiento a lo bruto: el tool_calls que
    # correspondía a este tool_results ya no está.
    messages = [_tool_results([_RESULT]), _assistant("son las 5"), _user("gracias")]

    result = sanitize_messages(messages)

    assert result == [_assistant("son las 5"), _user("gracias")]


def test_sanitize_drops_multiple_leading_orphans_defensively():
    messages = [_tool_results([_RESULT]), _tool_results([_RESULT]), _user("hola")]

    result = sanitize_messages(messages)

    assert result == [_user("hola")]


def test_sanitize_can_drop_everything_if_the_whole_history_is_orphaned():
    messages = [_tool_results([_RESULT])]

    assert sanitize_messages(messages) == []


def test_sanitize_drops_a_leading_tool_call_and_its_own_paired_result_in_cascade():
    # Un tool_calls al principio es inválido aunque su propio tool_results
    # siga intacto justo después (Gemini exige que toda llamada a una tool
    # venga después de un turno de usuario) — al descartarlo, su respuesta
    # queda huérfana y cae en cascada por la misma regla.
    messages = [_assistant("", tool_calls=[_CALL]), _tool_results([_RESULT]), _user("hola")]

    result = sanitize_messages(messages)

    assert result == [_user("hola")]


# --- validate_messages -------------------------------------------------------


def test_validate_accepts_empty_history():
    assert validate_messages([]) == []


def test_validate_accepts_plain_conversation():
    messages = [_user("hola"), _assistant("hola, soy JARVIS"), _user("¿cómo estás?")]
    assert validate_messages(messages) == []


def test_validate_accepts_a_complete_tool_round():
    messages = [
        _user("dime la hora"),
        _assistant("", tool_calls=[_CALL]),
        _tool_results([_RESULT]),
        _assistant("son las 5"),
    ]
    assert validate_messages(messages) == []


def test_validate_accepts_multiple_consecutive_tool_calls_in_one_round():
    call_a = ToolCall(id="call_a", name="info_sistema", input={})
    call_b = ToolCall(id="call_b", name="listar_ventanas", input={})
    messages = [
        _user("dame un resumen"),
        _assistant("", tool_calls=[call_a, call_b]),
        _tool_results(
            [
                ToolResult(tool_call_id="call_a", content="ok a"),
                ToolResult(tool_call_id="call_b", content="ok b"),
            ]
        ),
        _assistant("listo"),
    ]
    assert validate_messages(messages) == []


def test_validate_accepts_several_tools_across_several_rounds_in_one_conversation():
    call_1 = ToolCall(id="c1", name="info_sistema", input={})
    call_2 = ToolCall(id="c2", name="guardar_nota", input={})
    messages = [
        _user("consultá el sistema y guardá una nota"),
        _assistant("", tool_calls=[call_1]),
        _tool_results([ToolResult(tool_call_id="c1", content="ok")]),
        _assistant("", tool_calls=[call_2]),
        _tool_results([ToolResult(tool_call_id="c2", content="guardada")]),
        _assistant("listo, hecho"),
    ]
    assert validate_messages(messages) == []


def test_validate_rejects_a_tool_call_as_the_very_first_message():
    # Gemini exige que toda llamada a una tool venga después de un turno de
    # usuario — si es el primer mensaje de la conversación no hay nada
    # antes que lo justifique, aunque tenga su tool_results emparejado.
    messages = [_assistant("", tool_calls=[_CALL]), _tool_results([_RESULT])]

    problems = validate_messages(messages)

    assert any("es el primer mensaje del historial" in p for p in problems)


def test_validate_rejects_a_tool_call_preceded_by_another_assistant_turn():
    messages = [
        _user("hola"),
        _assistant("respuesta normal"),
        _assistant("", tool_calls=[_CALL]),
        _tool_results([_RESULT]),
    ]

    problems = validate_messages(messages)

    assert any("no es de rol 'user'" in p for p in problems)


def test_validate_rejects_an_orphaned_tool_call_with_nothing_after():
    messages = [_user("dime la hora"), _assistant("", tool_calls=[_CALL])]

    problems = validate_messages(messages)

    assert problems
    assert any("tool_results inmediatamente después" in p for p in problems)


def test_validate_rejects_a_tool_call_followed_by_a_plain_message():
    messages = [_user("dime la hora"), _assistant("", tool_calls=[_CALL]), _user("otra cosa")]

    problems = validate_messages(messages)

    assert any("tool_results inmediatamente después" in p for p in problems)


def test_validate_rejects_an_orphaned_tool_result_at_the_start():
    messages = [_tool_results([_RESULT]), _assistant("son las 5")]

    problems = validate_messages(messages)

    assert any("tool_results sin un tool_call inmediatamente antes" in p for p in problems)


def test_validate_rejects_a_tool_result_with_mismatched_id():
    messages = [
        _user("dime la hora"),
        _assistant("", tool_calls=[_CALL]),
        _tool_results([ToolResult(tool_call_id="otro_id", content="ok")]),
    ]

    problems = validate_messages(messages)

    assert any("sin llamada correspondiente" in p for p in problems)


def test_validate_rejects_duplicate_tool_call_ids():
    messages = [_user("x"), _assistant("", tool_calls=[_CALL, _CALL])]

    problems = validate_messages(messages)

    assert any("duplicados" in p for p in problems)


def test_validate_rejects_a_completely_empty_message():
    messages = [_user("hola"), Message(role="assistant")]

    problems = validate_messages(messages)

    assert any("completamente vacío" in p for p in problems)


def test_validate_accepts_a_message_with_only_an_image_and_no_text():
    # Fase 11: un mensaje de "analizar pantalla" puede no tener texto — no
    # debe marcarse como vacío solo porque content=="".
    messages = [Message(role="user", content="", images=[b"png-bytes"])]

    assert validate_messages(messages) == []


def test_validate_after_sanitize_is_clean_for_the_truncation_scenario():
    # El escenario real del bug: un recorte a lo bruto deja un tool_results
    # huérfano al principio. sanitize_messages() lo arregla y
    # validate_messages() ya no debe encontrar problemas.
    messages = [_tool_results([_RESULT]), _assistant("son las 5"), _user("gracias")]

    assert validate_messages(sanitize_messages(messages)) == []
