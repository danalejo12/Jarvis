from __future__ import annotations

from typing import Any

from google import genai
from google.genai import types

from app.interfaces.llm_provider import LLMProvider, LLMResponse, Message, ToolCall

DEFAULT_MAX_OUTPUT_TOKENS = 4096


class GoogleProvider(LLMProvider):
    """Implementación de LLMProvider sobre la API de Google Gemini (google-genai)."""

    def __init__(
        self,
        api_key: str,
        model: str,
        system_prompt: str | None = None,
        max_output_tokens: int = DEFAULT_MAX_OUTPUT_TOKENS,
    ) -> None:
        self._client = genai.Client(api_key=api_key)
        self._model = model
        self._system_prompt = system_prompt
        self._max_output_tokens = max_output_tokens

    async def generate(
        self, messages: list[Message], tools: list[dict[str, Any]] | None = None
    ) -> LLMResponse:
        config_kwargs: dict[str, Any] = {
            "max_output_tokens": self._max_output_tokens,
            # Ejecutamos el bucle de tool calling nosotros mismos desde
            # JarvisCore; el SDK no debe intentar llamar funciones por su cuenta.
            "automatic_function_calling": types.AutomaticFunctionCallingConfig(disable=True),
        }
        if self._system_prompt:
            config_kwargs["system_instruction"] = self._system_prompt
        if tools:
            config_kwargs["tools"] = [
                types.Tool(
                    function_declarations=[
                        types.FunctionDeclaration(
                            name=tool["name"],
                            description=tool["description"],
                            parameters_json_schema=tool["input_schema"],
                        )
                        for tool in tools
                    ]
                )
            ]

        response = await self._client.aio.models.generate_content(
            model=self._model,
            contents=[self._to_gemini_content(m) for m in messages],
            config=types.GenerateContentConfig(**config_kwargs),
        )

        candidate = response.candidates[0]
        text_parts: list[str] = []
        tool_calls: list[ToolCall] = []
        for index, part in enumerate(candidate.content.parts or []):
            if part.text:
                text_parts.append(part.text)
            elif part.function_call:
                fc = part.function_call
                # Gemini exige que el thought_signature de cada function_call
                # se reenvíe sin cambios en el siguiente turno o rechaza la
                # request (400 INVALID_ARGUMENT); lo guardamos en metadata
                # para poder reconstruirlo en _to_gemini_content.
                metadata = {"thought_signature": part.thought_signature} if part.thought_signature else {}
                tool_calls.append(
                    ToolCall(
                        id=fc.id or f"call_{index}", name=fc.name, input=fc.args or {}, metadata=metadata
                    )
                )

        finish_reason = candidate.finish_reason
        return LLMResponse(
            content="".join(text_parts),
            tool_calls=tool_calls,
            stop_reason=getattr(finish_reason, "name", str(finish_reason)) if finish_reason else "STOP",
        )

    @staticmethod
    def _to_gemini_content(message: Message) -> types.Content:
        # Gemini usa "model" en vez de "assistant" para el turno del asistente.
        role = "model" if message.role == "assistant" else "user"

        if message.tool_calls:
            parts = []
            if message.content:
                parts.append(types.Part(text=message.content))
            parts.extend(
                types.Part(
                    function_call=types.FunctionCall(id=call.id, name=call.name, args=call.input),
                    thought_signature=call.metadata.get("thought_signature"),
                )
                for call in message.tool_calls
            )
            return types.Content(role=role, parts=parts)

        if message.tool_results:
            parts = [
                types.Part(
                    function_response=types.FunctionResponse(
                        id=result.tool_call_id,
                        name=result.name,
                        response={"error": result.content}
                        if result.is_error
                        else {"result": result.content},
                    )
                )
                for result in message.tool_results
            ]
            return types.Content(role="user", parts=parts)

        parts: list[types.Part] = []
        if message.content:
            parts.append(types.Part(text=message.content))
        parts.extend(types.Part.from_bytes(data=image, mime_type="image/png") for image in message.images)
        if not parts:
            parts = [types.Part(text="")]
        return types.Content(role=role, parts=parts)
