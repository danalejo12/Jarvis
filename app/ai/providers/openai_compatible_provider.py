from __future__ import annotations

import base64
import json
from typing import Any

from openai import AsyncOpenAI

from app.interfaces.llm_provider import LLMProvider, LLMResponse, Message, ToolCall

DEFAULT_MAX_TOKENS = 4096
REASONING_MIN_COMPLETION_TOKENS = 16000
_REASONING_MODEL_PREFIXES = ("gpt-5", "gpt-6", "o1", "o3", "o4")


def uses_completion_tokens(model: str) -> bool:
    """Modelos de razonamiento de OpenAI: usan `max_completion_tokens`."""
    nombre = model.lower().split("/")[-1]
    return nombre.startswith(_REASONING_MODEL_PREFIXES)


class OpenAICompatibleProvider(LLMProvider):
    """Implementación de LLMProvider para APIs que hablan el formato de
    OpenAI (Chat Completions): Groq, OpenRouter, y el propio OpenAI."""

    def __init__(
        self,
        api_key: str,
        model: str,
        base_url: str | None = None,
        system_prompt: str | None = None,
        max_tokens: int = DEFAULT_MAX_TOKENS,
        default_headers: dict[str, str] | None = None,
    ) -> None:
        self._client = AsyncOpenAI(api_key=api_key, base_url=base_url, default_headers=default_headers)
        self._model = model
        self._system_prompt = system_prompt
        self._max_tokens = max_tokens

    async def generate(
        self, messages: list[Message], tools: list[dict[str, Any]] | None = None
    ) -> LLMResponse:
        wire_messages: list[dict[str, Any]] = []
        if self._system_prompt:
            wire_messages.append({"role": "system", "content": self._system_prompt})
        for message in messages:
            wire_messages.extend(self._to_openai_messages(message))

        kwargs: dict[str, Any] = {"model": self._model, "messages": wire_messages}
        if uses_completion_tokens(self._model):
            # gpt-5/o-series rechazan `max_tokens` y gastan parte del presupuesto
            # razonando: sin margen devuelven respuestas vacías.
            kwargs["max_completion_tokens"] = max(self._max_tokens, REASONING_MIN_COMPLETION_TOKENS)
        else:
            kwargs["max_tokens"] = self._max_tokens
        if tools:
            kwargs["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": tool["name"],
                        "description": tool["description"],
                        "parameters": tool["input_schema"],
                    },
                }
                for tool in tools
            ]

        response = await self._client.chat.completions.create(**kwargs)
        choice = response.choices[0]
        message_out = choice.message

        tool_calls = [
            ToolCall(id=call.id, name=call.function.name, input=json.loads(call.function.arguments or "{}"))
            for call in message_out.tool_calls or []
        ]

        return LLMResponse(
            content=message_out.content or "",
            tool_calls=tool_calls,
            stop_reason=choice.finish_reason or "stop",
        )

    @staticmethod
    def _to_openai_messages(message: Message) -> list[dict[str, Any]]:
        if message.tool_calls:
            return [
                {
                    "role": "assistant",
                    "content": message.content or None,
                    "tool_calls": [
                        {
                            "id": call.id,
                            "type": "function",
                            "function": {"name": call.name, "arguments": json.dumps(call.input)},
                        }
                        for call in message.tool_calls
                    ],
                }
            ]

        if message.tool_results:
            # A diferencia de Anthropic (un solo turno "user" con varios
            # bloques tool_result), OpenAI espera un mensaje "tool" por cada
            # resultado.
            return [
                {"role": "tool", "tool_call_id": result.tool_call_id, "content": result.content}
                for result in message.tool_results
            ]

        if message.images:
            parts: list[dict[str, Any]] = []
            if message.content:
                parts.append({"type": "text", "text": message.content})
            parts.extend(
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:image/png;base64,{base64.b64encode(image).decode('ascii')}"},
                }
                for image in message.images
            )
            return [{"role": message.role, "content": parts}]

        return [{"role": message.role, "content": message.content}]
