from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any

import pytest

from app.ai.providers import openai_compatible_provider as provider_module
from app.ai.providers.openai_compatible_provider import OpenAICompatibleProvider
from app.interfaces.llm_provider import Message, ToolCall, ToolResult


class _FakeCompletions:
    def __init__(self, response: Any) -> None:
        self._response = response
        self.last_kwargs: dict[str, Any] | None = None

    async def create(self, **kwargs: Any) -> Any:
        self.last_kwargs = kwargs
        return self._response


class _FakeChat:
    def __init__(self, response: Any) -> None:
        self.completions = _FakeCompletions(response)


class _FakeAsyncOpenAI:
    def __init__(self, response: Any, **_: Any) -> None:
        self.chat = _FakeChat(response)


def _response(content: str, tool_calls: list[Any] | None = None, finish_reason: str = "stop") -> SimpleNamespace:
    message = SimpleNamespace(content=content, tool_calls=tool_calls)
    return SimpleNamespace(choices=[SimpleNamespace(message=message, finish_reason=finish_reason)])


def _tool_call(id_: str, name: str, arguments: dict[str, Any]) -> SimpleNamespace:
    return SimpleNamespace(id=id_, function=SimpleNamespace(name=name, arguments=json.dumps(arguments)))


@pytest.fixture
def patch_client(monkeypatch):
    def _patch(response: Any) -> _FakeCompletions:
        fake = _FakeAsyncOpenAI(response)
        monkeypatch.setattr(provider_module, "AsyncOpenAI", lambda *a, **kw: fake)
        return fake.chat.completions

    return _patch


async def test_generate_extracts_text_response(patch_client):
    fake = patch_client(_response("Hola desde Groq"))
    provider = OpenAICompatibleProvider(api_key="test-key", model="llama-3.3-70b-versatile")

    result = await provider.generate([Message(role="user", content="hola")])

    assert result.content == "Hola desde Groq"
    assert result.tool_calls == []
    assert fake.last_kwargs["messages"] == [{"role": "user", "content": "hola"}]


async def test_generate_extracts_tool_calls(patch_client):
    fake = patch_client(
        _response("", tool_calls=[_tool_call("call_1", "get_weather", {"city": "Bogotá"})], finish_reason="tool_calls")
    )
    provider = OpenAICompatibleProvider(api_key="test-key", model="llama-3.3-70b-versatile")

    result = await provider.generate(
        [Message(role="user", content="clima")],
        tools=[{"name": "get_weather", "description": "...", "input_schema": {"type": "object"}}],
    )

    assert result.tool_calls == [ToolCall(id="call_1", name="get_weather", input={"city": "Bogotá"})]
    assert result.stop_reason == "tool_calls"
    assert fake.last_kwargs["tools"][0]["function"]["name"] == "get_weather"


async def test_generate_serializes_tool_calls_and_results(patch_client):
    fake = patch_client(_response("listo"))
    provider = OpenAICompatibleProvider(api_key="test-key", model="llama-3.3-70b-versatile")

    messages = [
        Message(role="user", content="usa echo"),
        Message(role="assistant", tool_calls=[ToolCall(id="call_1", name="echo", input={"text": "hi"})]),
        Message(role="user", tool_results=[ToolResult(tool_call_id="call_1", content="hi", name="echo")]),
    ]

    await provider.generate(messages)

    sent = fake.last_kwargs["messages"]
    assert sent[1]["role"] == "assistant"
    assert sent[1]["tool_calls"][0]["function"]["name"] == "echo"
    assert sent[2] == {"role": "tool", "tool_call_id": "call_1", "content": "hi"}


async def test_generate_includes_system_prompt_as_first_message(patch_client):
    fake = patch_client(_response("ok"))
    provider = OpenAICompatibleProvider(
        api_key="test-key", model="llama-3.3-70b-versatile", system_prompt="Eres JARVIS."
    )

    await provider.generate([Message(role="user", content="hola")])

    assert fake.last_kwargs["messages"][0] == {"role": "system", "content": "Eres JARVIS."}


async def test_generate_serializes_images_as_data_uri(patch_client):
    import base64

    fake = patch_client(_response("veo un dashboard"))
    provider = OpenAICompatibleProvider(api_key="test-key", model="llama-3.3-70b-versatile")
    imagen = b"contenido-png-falso"

    await provider.generate([Message(role="user", content="¿qué ves?", images=[imagen])])

    sent = fake.last_kwargs["messages"][0]
    assert sent["content"][0] == {"type": "text", "text": "¿qué ves?"}
    b64 = base64.b64encode(imagen).decode("ascii")
    assert sent["content"][1] == {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}}


async def test_client_receives_base_url(monkeypatch):
    captured: dict[str, Any] = {}

    def _fake_async_openai(**kwargs: Any) -> _FakeAsyncOpenAI:
        captured.update(kwargs)
        return _FakeAsyncOpenAI(_response("ok"))

    monkeypatch.setattr(provider_module, "AsyncOpenAI", _fake_async_openai)

    OpenAICompatibleProvider(
        api_key="test-key", model="m", base_url="https://api.groq.com/openai/v1"
    )

    assert captured["base_url"] == "https://api.groq.com/openai/v1"
    assert captured["api_key"] == "test-key"
