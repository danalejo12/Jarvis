from __future__ import annotations

import base64
from typing import Any

from anthropic import AsyncAnthropic

from app.interfaces.llm_provider import LLMProvider, LLMResponse, Message, ToolCall

DEFAULT_MAX_TOKENS = 4096


class AnthropicProvider(LLMProvider):
    """Implementación de LLMProvider sobre la API de Anthropic (Claude)."""

    def __init__(
        self,
        api_key: str,
        model: str,
        system_prompt: str | None = None,
        max_tokens: int = DEFAULT_MAX_TOKENS,
    ) -> None:
        self._client = AsyncAnthropic(api_key=api_key) if api_key else AsyncAnthropic()
        self._model = model
        self._system_prompt = system_prompt
        self._max_tokens = max_tokens

    async def generate(
        self, messages: list[Message], tools: list[dict[str, Any]] | None = None
    ) -> LLMResponse:
        kwargs: dict[str, Any] = {
            "model": self._model,
            "max_tokens": self._max_tokens,
            "messages": [self._to_anthropic_message(m) for m in messages],
        }
        if self._system_prompt:
            kwargs["system"] = self._system_prompt
        if tools:
            kwargs["tools"] = tools

        response = await self._client.messages.create(**kwargs)

        text_parts: list[str] = []
        tool_calls: list[ToolCall] = []
        for block in response.content:
            if block.type == "text":
                text_parts.append(block.text)
            elif block.type == "tool_use":
                tool_calls.append(ToolCall(id=block.id, name=block.name, input=block.input))

        return LLMResponse(
            content="".join(text_parts),
            tool_calls=tool_calls,
            stop_reason=response.stop_reason or "end_turn",
        )

    @staticmethod
    def _to_anthropic_message(message: Message) -> dict[str, Any]:
        if message.tool_calls:
            blocks: list[dict[str, Any]] = []
            if message.content:
                blocks.append({"type": "text", "text": message.content})
            blocks.extend(
                {"type": "tool_use", "id": call.id, "name": call.name, "input": call.input}
                for call in message.tool_calls
            )
            return {"role": message.role, "content": blocks}

        if message.tool_results:
            blocks = [
                {
                    "type": "tool_result",
                    "tool_use_id": result.tool_call_id,
                    "content": result.content,
                    "is_error": result.is_error,
                }
                for result in message.tool_results
            ]
            return {"role": message.role, "content": blocks}

        if message.images:
            blocks = []
            if message.content:
                blocks.append({"type": "text", "text": message.content})
            blocks.extend(
                {
                    "type": "image",
                    "source": {
                        "type": "base64",
                        "media_type": "image/png",
                        "data": base64.b64encode(image).decode("ascii"),
                    },
                }
                for image in message.images
            )
            return {"role": message.role, "content": blocks}

        return {"role": message.role, "content": message.content}
