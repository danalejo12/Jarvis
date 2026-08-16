from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from app.ai.providers import google_provider as provider_module
from app.ai.providers.google_provider import GoogleProvider
from app.interfaces.llm_provider import Message, ToolCall, ToolResult


class _FakeAioModels:
    def __init__(self, response: Any) -> None:
        self._response = response
        self.last_kwargs: dict[str, Any] | None = None

    async def generate_content(self, **kwargs: Any) -> Any:
        self.last_kwargs = kwargs
        return self._response


class _FakeAio:
    def __init__(self, response: Any) -> None:
        self.models = _FakeAioModels(response)


class _FakeClient:
    def __init__(self, response: Any, **_: Any) -> None:
        self.aio = _FakeAio(response)


def _text_part(text: str) -> SimpleNamespace:
    return SimpleNamespace(text=text, function_call=None, thought_signature=None)


def _function_call_part(
    id_: str, name: str, args: dict[str, Any], thought_signature: bytes | None = None
) -> SimpleNamespace:
    return SimpleNamespace(
        text=None,
        function_call=SimpleNamespace(id=id_, name=name, args=args),
        thought_signature=thought_signature,
    )


def _response(parts: list[Any], finish_reason: str = "STOP") -> SimpleNamespace:
    return SimpleNamespace(
        candidates=[
            SimpleNamespace(
                content=SimpleNamespace(parts=parts),
                finish_reason=SimpleNamespace(name=finish_reason),
            )
        ]
    )


@pytest.fixture
def patch_client(monkeypatch):
    def _patch(response: Any) -> _FakeAioModels:
        fake = _FakeClient(response)
        monkeypatch.setattr(provider_module.genai, "Client", lambda *a, **kw: fake)
        return fake.aio.models

    return _patch


async def test_generate_extracts_text_response(patch_client):
    fake_models = patch_client(_response([_text_part("Hola desde Gemini")]))
    provider = GoogleProvider(api_key="test-key", model="gemini-2.5-flash")

    result = await provider.generate([Message(role="user", content="hola")])

    assert result.content == "Hola desde Gemini"
    assert result.tool_calls == []
    assert fake_models.last_kwargs["model"] == "gemini-2.5-flash"


async def test_generate_extracts_tool_calls(patch_client):
    fake_models = patch_client(
        _response([_function_call_part("call_1", "get_weather", {"city": "Bogotá"})])
    )
    provider = GoogleProvider(api_key="test-key", model="gemini-2.5-flash")

    result = await provider.generate(
        [Message(role="user", content="clima en Bogotá")],
        tools=[{"name": "get_weather", "description": "...", "input_schema": {"type": "object"}}],
    )

    assert result.tool_calls == [ToolCall(id="call_1", name="get_weather", input={"city": "Bogotá"})]
    assert fake_models.last_kwargs["config"].tools is not None


async def test_generate_maps_assistant_role_to_model(patch_client):
    fake_models = patch_client(_response([_text_part("ok")]))
    provider = GoogleProvider(api_key="test-key", model="gemini-2.5-flash")

    await provider.generate(
        [
            Message(role="user", content="hola"),
            Message(role="assistant", content="hola, ¿en qué ayudo?"),
        ]
    )

    contents = fake_models.last_kwargs["contents"]
    assert contents[0].role == "user"
    assert contents[1].role == "model"


async def test_generate_includes_system_instruction(patch_client):
    fake_models = patch_client(_response([_text_part("ok")]))
    provider = GoogleProvider(api_key="test-key", model="gemini-2.5-flash", system_prompt="Eres JARVIS.")

    await provider.generate([Message(role="user", content="hola")])

    assert fake_models.last_kwargs["config"].system_instruction == "Eres JARVIS."


async def test_generate_serializes_tool_results_as_function_response(patch_client):
    fake_models = patch_client(_response([_text_part("listo")]))
    provider = GoogleProvider(api_key="test-key", model="gemini-2.5-flash")

    await provider.generate(
        [
            Message(role="user", content="usa echo"),
            Message(
                role="assistant",
                tool_calls=[ToolCall(id="call_1", name="echo", input={"text": "hi"})],
            ),
            Message(
                role="user",
                tool_results=[ToolResult(tool_call_id="call_1", content="hi", name="echo")],
            ),
        ]
    )

    contents = fake_models.last_kwargs["contents"]
    tool_result_content = contents[-1]
    function_response = tool_result_content.parts[0].function_response
    assert function_response.name == "echo"
    assert function_response.response == {"result": "hi"}


async def test_generate_includes_image_parts(patch_client):
    fake_models = patch_client(_response([_text_part("veo un dashboard")]))
    provider = GoogleProvider(api_key="test-key", model="gemini-2.5-flash")
    imagen = b"contenido-png-falso"

    await provider.generate([Message(role="user", content="¿qué ves?", images=[imagen])])

    parts = fake_models.last_kwargs["contents"][0].parts
    assert len(parts) == 2
    assert parts[0].text == "¿qué ves?"
    assert parts[1].inline_data.data == imagen
    assert parts[1].inline_data.mime_type == "image/png"


async def test_generate_handles_image_only_message_without_text(patch_client):
    fake_models = patch_client(_response([_text_part("veo algo")]))
    provider = GoogleProvider(api_key="test-key", model="gemini-2.5-flash")

    await provider.generate([Message(role="user", content="", images=[b"png-bytes"])])

    parts = fake_models.last_kwargs["contents"][0].parts
    assert len(parts) == 1
    assert parts[0].inline_data.data == b"png-bytes"


async def test_thought_signature_is_captured_and_replayed(patch_client):
    fake_models = patch_client(
        _response([_function_call_part("call_1", "echo", {"text": "hi"}, thought_signature=b"opaque-sig")])
    )
    provider = GoogleProvider(api_key="test-key", model="gemini-2.5-flash")

    result = await provider.generate(
        [Message(role="user", content="usa echo")],
        tools=[{"name": "echo", "description": "...", "input_schema": {"type": "object"}}],
    )

    assert result.tool_calls[0].metadata == {"thought_signature": b"opaque-sig"}

    # Al continuar la conversación, el thought_signature debe viajar de
    # vuelta sin cambios en el content del turno del asistente.
    fake_models2 = patch_client(_response([_text_part("listo")]))
    provider2 = GoogleProvider(api_key="test-key", model="gemini-2.5-flash")
    await provider2.generate(
        [
            Message(role="user", content="usa echo"),
            Message(role="assistant", tool_calls=result.tool_calls),
        ]
    )

    replayed_part = fake_models2.last_kwargs["contents"][1].parts[0]
    assert replayed_part.thought_signature == b"opaque-sig"
