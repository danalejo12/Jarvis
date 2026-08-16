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
