from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from app.ai.headroom_compression import (
    _dict_to_message,
    _message_to_dict,
    compress_context,
)
from app.interfaces.llm_provider import Message, ToolCall, ToolResult


class TestMessageToDict:
    def test_simple_user_message(self):
        msg = Message(role="user", content="Hola")
        d = _message_to_dict(msg)
        assert d == {"role": "user", "content": "Hola"}

    def test_assistant_with_tool_calls(self):
        tc = ToolCall(id="c1", name="echo", input={"text": "hi"})
        msg = Message(role="assistant", content="", tool_calls=[tc])
        d = _message_to_dict(msg)
        assert d["role"] == "assistant"
        assert len(d["tool_calls"]) == 1
        assert d["tool_calls"][0]["id"] == "c1"

    def test_user_with_tool_results(self):
        tr = ToolResult(tool_call_id="c1", content="ok")
        msg = Message(role="user", tool_results=[tr])
        d = _message_to_dict(msg)
        assert d["role"] == "user"
        assert isinstance(d["content"], list)
        assert d["content"][0]["type"] == "tool_result"

    def test_message_with_images(self):
        msg = Message(role="user", content="look", images=[b"\x89PNG"])
        d = _message_to_dict(msg)
        assert d["images"] == [b"\x89PNG"]


class TestDictToMessage:
    def test_simple_user(self):
        d = {"role": "user", "content": "Hola"}
        msg = _dict_to_message(d)
        assert msg.role == "user"
        assert msg.content == "Hola"
        assert msg.tool_calls == []
        assert msg.tool_results == []

    def test_assistant_with_tool_calls(self):
        d = {
            "role": "assistant",
            "content": "",
            "tool_calls": [{"id": "c1", "name": "echo", "input": {"text": "hi"}}],
        }
        msg = _dict_to_message(d)
        assert len(msg.tool_calls) == 1
        assert msg.tool_calls[0].name == "echo"

    def test_tool_result_content_list(self):
        d = {
            "role": "user",
            "content": [
                {"type": "tool_result", "tool_use_id": "c1", "content": "ok", "is_error": False},
            ],
        }
        msg = _dict_to_message(d)
        assert len(msg.tool_results) == 1
        assert msg.tool_results[0].tool_call_id == "c1"
        assert msg.tool_results[0].content == "ok"


class TestCompressContext:
    def test_short_messages_pass_through(self):
        msgs = [Message(role="user", content="hi")]
        result = compress_context(msgs)
        assert result is msgs

    def test_two_messages_pass_through(self):
        msgs = [Message(role="user", content="hi"), Message(role="assistant", content="hello")]
        result = compress_context(msgs)
        assert result is msgs

    def test_compress_calls_headroom(self):
        msgs = [
            Message(role="user", content="a"),
            Message(role="assistant", content="b"),
            Message(role="user", content="c"),
        ]
        mock_result = MagicMock()
        mock_result.messages = [{"role": "user", "content": "a c"}]
        mock_result.tokens_before = 100
        mock_result.tokens_after = 50
        mock_result.compression_ratio = 0.5

        with patch("app.ai.headroom_compression._headroom_compress", return_value=mock_result) as mock_compress:
            result = compress_context(msgs, model="gpt-4o")
            mock_compress.assert_called_once()

        assert len(result) == 1
        assert result[0].content == "a c"

    def test_fallback_on_headroom_error(self):
        msgs = [
            Message(role="user", content="a"),
            Message(role="assistant", content="b"),
            Message(role="user", content="c"),
        ]
        with patch("app.ai.headroom_compression._headroom_compress", side_effect=RuntimeError("fail")):
            result = compress_context(msgs)
        assert result is msgs

    def test_fallback_when_headroom_not_installed(self):
        import app.ai.headroom_compression as mod

        old = mod._HEADROOM_AVAILABLE
        mod._HEADROOM_AVAILABLE = False
        try:
            msgs = [Message(role="user", content="a"), Message(role="assistant", content="b"), Message(role="user", content="c")]
            result = compress_context(msgs)
            assert result is msgs
        finally:
            mod._HEADROOM_AVAILABLE = old
