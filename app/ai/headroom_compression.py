from __future__ import annotations

import logging
from typing import Any

from app.interfaces.llm_provider import Message, ToolCall, ToolResult

log = logging.getLogger(__name__)

_HEADROOM_AVAILABLE = True
try:
    from headroom import compress as _headroom_compress
except ImportError:
    _HEADROOM_AVAILABLE = False


def _message_to_dict(msg: Message) -> dict[str, Any]:
    d: dict[str, Any] = {"role": msg.role, "content": msg.content}
    if msg.tool_calls:
        d["tool_calls"] = [
            {"id": tc.id, "name": tc.name, "input": tc.input}
            for tc in msg.tool_calls
        ]
    if msg.tool_results:
        d["content"] = [
            {"type": "tool_result", "tool_use_id": tr.tool_call_id, "content": tr.content, "is_error": tr.is_error}
            for tr in msg.tool_results
        ]
        d["role"] = "user"
    if msg.images:
        d["images"] = list(msg.images)
    return d


def _dict_to_message(d: dict[str, Any]) -> Message:
    role = d.get("role", "user")
    content = d.get("content", "")
    if isinstance(content, list):
        tool_results = []
        text_parts = []
        for part in content:
            if isinstance(part, dict) and part.get("type") == "tool_result":
                tool_results.append(ToolResult(
                    tool_call_id=part.get("tool_use_id", ""),
                    content=part.get("content", ""),
                    is_error=part.get("is_error", False),
                ))
            elif isinstance(part, str):
                text_parts.append(part)
            elif isinstance(part, dict) and "text" in part:
                text_parts.append(part["text"])
        content = "\n".join(text_parts)
        return Message(role=role, content=content, tool_results=tool_results)

    tool_calls = []
    if "tool_calls" in d:
        for tc in d["tool_calls"]:
            tool_calls.append(ToolCall(
                id=tc.get("id", ""),
                name=tc.get("name", ""),
                input=tc.get("input", {}),
            ))

    images = d.get("images", [])
    return Message(role=role, content=content, tool_calls=tool_calls, images=images)


def compress_context(messages: list[Message], model: str = "gpt-4o") -> list[Message]:
    if any(m.user_request is not None or m.is_control for m in messages):
        # Local reference budgeting requires the exact original request and
        # its boundary. Do not let a generic compressor rewrite either.
        return messages
    if not _HEADROOM_AVAILABLE:
        log.debug("Headroom no instalado — sin compresión.")
        return messages
    if len(messages) <= 2:
        return messages
    try:
        dicts = [_message_to_dict(m) for m in messages]
        result = _headroom_compress(dicts, model=model)
        out = [_dict_to_message(d) for d in result.messages]
        log.debug(
            "Headroom: %d → %d tokens (%.0f%% ahorro)",
            result.tokens_before, result.tokens_after,
            result.compression_ratio * 100,
        )
        return out
    except Exception:
        log.debug("Headroom falló — usando mensajes originales.", exc_info=True)
        return messages
