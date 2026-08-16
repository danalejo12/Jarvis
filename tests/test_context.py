from __future__ import annotations

from app.ai.context import ConversationContext
from app.database.db import connect, init_db
from app.interfaces.llm_provider import ToolCall, ToolResult


def _make_context(tmp_path, max_messages: int = 40) -> tuple[ConversationContext, "Path"]:
    db_path = tmp_path / "jarvis.db"
    init_db(db_path)
    return ConversationContext(db_path, max_messages=max_messages), db_path


def test_add_user_message_persists_to_db(tmp_path):
    context, db_path = _make_context(tmp_path)

    context.add_user_message("hola")

    assert context.messages[-1].content == "hola"
    with connect(db_path) as conn:
        row = conn.execute("SELECT role, content FROM conversations").fetchone()
    assert row["role"] == "user"
    assert row["content"] == "hola"


def test_add_user_message_accepts_images(tmp_path):
    context, _ = _make_context(tmp_path)

    context.add_user_message("¿qué ves?", images=[b"png-bytes"])

    assert context.messages[-1].images == [b"png-bytes"]


def test_add_assistant_message_with_tool_calls_is_not_persisted_when_empty(tmp_path):
    context, db_path = _make_context(tmp_path)

    context.add_assistant_message("", tool_calls=[ToolCall(id="1", name="x", input={})])

    with connect(db_path) as conn:
        count = conn.execute("SELECT COUNT(*) AS n FROM conversations").fetchone()["n"]
    assert count == 0
    assert context.messages[-1].tool_calls[0].name == "x"


def test_add_tool_results_kept_in_memory(tmp_path):
    context, _ = _make_context(tmp_path)

    context.add_tool_results([ToolResult(tool_call_id="1", content="ok")])

    assert context.messages[-1].tool_results[0].content == "ok"


def test_history_is_trimmed_to_max_messages(tmp_path):
    context, _ = _make_context(tmp_path, max_messages=3)

    for i in range(5):
        context.add_user_message(f"mensaje {i}")

    assert len(context.messages) == 3
    assert context.messages[0].content == "mensaje 2"
    assert context.messages[-1].content == "mensaje 4"


def _run_tool_round(context: ConversationContext, marker: str) -> None:
    """Simula una ronda completa de tool calling tal como la arma
    JarvisCore.think(): assistant(tool_calls) seguido de user(tool_results)."""
    context.add_assistant_message("", tool_calls=[ToolCall(id=f"call_{marker}", name="tool", input={})])
    context.add_tool_results([ToolResult(tool_call_id=f"call_{marker}", content=f"resultado {marker}")])


def _assert_no_orphaned_tool_results(context: ConversationContext) -> None:
    messages = context.messages
    for index, message in enumerate(messages):
        if message.tool_results:
            assert index > 0, "quedó un tool_results como primer mensaje (huérfano)"
            assert messages[index - 1].tool_calls, "el tool_results no tiene su tool_call inmediatamente antes"


def test_truncation_never_leaves_an_orphaned_tool_result_near_the_limit(tmp_path):
    # El bug real: una ronda de tool calling que cae justo en el borde del
    # recorte no debe partirse en dos.
    context, _ = _make_context(tmp_path, max_messages=4)

    context.add_user_message("mensaje 0")
    context.add_user_message("mensaje 1")
    _run_tool_round(context, "a")  # ronda que va a terminar justo en el borde
    context.add_user_message("mensaje 2")

    _assert_no_orphaned_tool_results(context)


def test_truncation_exactly_at_the_limit_keeps_the_tool_round_intact(tmp_path):
    context, _ = _make_context(tmp_path, max_messages=2)

    _run_tool_round(context, "a")  # exactamente 2 mensajes: el límite justo

    assert len(context.messages) == 2
    _assert_no_orphaned_tool_results(context)


def test_tool_result_exactly_after_the_limit_does_not_orphan_the_pair(tmp_path):
    context, _ = _make_context(tmp_path, max_messages=1)

    _run_tool_round(context, "a")

    # Con max_messages=1 no hay forma de mantener el par completo: se
    # descarta el tool_results huérfano y no queda nada — nunca se manda un
    # tool_results solo.
    _assert_no_orphaned_tool_results(context)


def test_repeated_truncation_never_orphans_a_tool_result(tmp_path):
    context, _ = _make_context(tmp_path, max_messages=5)

    for i in range(30):
        context.add_user_message(f"mensaje {i}")
        if i % 3 == 0:
            _run_tool_round(context, str(i))
        _assert_no_orphaned_tool_results(context)

    assert len(context.messages) <= 5


def test_multiple_consecutive_tool_calls_survive_truncation(tmp_path):
    context, _ = _make_context(tmp_path, max_messages=6)

    for i in range(10):
        context.add_user_message(f"pedido {i}")
        _run_tool_round(context, str(i))
        _assert_no_orphaned_tool_results(context)
