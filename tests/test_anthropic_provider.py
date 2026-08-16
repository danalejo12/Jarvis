from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from app.ai.providers import anthropic_provider as provider_module
from app.ai.providers.anthropic_provider import AnthropicProvider
from app.interfaces.llm_provider import Message, ToolCall, ToolResult


class _FakeMessages:
    def __init__(self, response: Any) -> None:
        self._response = response
        self.last_kwargs: dict[str, Any] | None = None

    async def create(self, **kwargs: Any) -> Any:
        self.last_kwargs = kwargs
        return self._response


class _FakeAsyncAnthropic:
    def __init__(self, response: Any, **_: Any) -> None:
        self.messages = _FakeMessages(response)


def _text_block(text: str) -> SimpleNamespace:
    return SimpleNamespace(type="text", text=text)


def _tool_use_block(id_: str, name: str, input_: dict[str, Any]) -> SimpleNamespace:
    return SimpleNamespace(type="tool_use", id=id_, name=name, input=input_)


@pytest.fixture
def patch_client(monkeypatch):
    def _patch(response: Any) -> _FakeAsyncAnthropic:
        fake = _FakeAsyncAnthropic(response)
        monkeypatch.setattr(provider_module, "AsyncAnthropic", lambda *a, **kw: fake)
        return fake

    return _patch


async def test_generate_extracts_text_response(patch_client):
    response = SimpleNamespace(content=[_text_block("Hola desde Claude")], stop_reason="end_turn")
    fake = patch_client(response)
    provider = AnthropicProvider(api_key="test-key", model="claude-sonnet-5")

    result = await provider.generate([Message(role="user", content="hola")])

    assert result.content == "Hola desde Claude"
    assert result.tool_calls == []
    assert fake.messages.last_kwargs["model"] == "claude-sonnet-5"
    assert fake.messages.last_kwargs["messages"] == [{"role": "user", "content": "hola"}]
    assert "tools" not in fake.messages.last_kwargs


async def test_generate_extracts_tool_calls(patch_client):
    response = SimpleNamespace(
        content=[
            _text_block("Voy a consultar el clima"),
            _tool_use_block("call_1", "get_weather", {"city": "Bogotá"}),
        ],
        stop_reason="tool_use",
    )
    patch_client(response)
    provider = AnthropicProvider(api_key="test-key", model="claude-sonnet-5")

    result = await provider.generate(
        [Message(role="user", content="clima en Bogotá")],
        tools=[{"name": "get_weather", "description": "...", "input_schema": {}}],
    )

    assert result.content == "Voy a consultar el clima"
    assert result.tool_calls == [ToolCall(id="call_1", name="get_weather", input={"city": "Bogotá"})]
    assert result.stop_reason == "tool_use"


async def test_generate_serializes_assistant_tool_calls_and_tool_results(patch_client):
    response = SimpleNamespace(content=[_text_block("listo")], stop_reason="end_turn")
    fake = patch_client(response)
    provider = AnthropicProvider(api_key="test-key", model="claude-sonnet-5")

    messages = [
        Message(role="user", content="usa la tool"),
        Message(
            role="assistant",
            content="",
            tool_calls=[ToolCall(id="call_1", name="echo", input={"text": "hi"})],
        ),
        Message(role="user", tool_results=[ToolResult(tool_call_id="call_1", content="hi")]),
    ]

    await provider.generate(messages)

    sent = fake.messages.last_kwargs["messages"]
    assert sent[1] == {
        "role": "assistant",
        "content": [{"type": "tool_use", "id": "call_1", "name": "echo", "input": {"text": "hi"}}],
    }
    assert sent[2] == {
        "role": "user",
        "content": [
            {"type": "tool_result", "tool_use_id": "call_1", "content": "hi", "is_error": False}
        ],
    }


async def test_generate_serializes_images_as_base64_blocks(patch_client):
    import base64

    response = SimpleNamespace(content=[_text_block("veo un dashboard")], stop_reason="end_turn")
    fake = patch_client(response)
    provider = AnthropicProvider(api_key="test-key", model="claude-sonnet-5")
    imagen = b"contenido-png-falso"

    await provider.generate([Message(role="user", content="¿qué ves?", images=[imagen])])

    sent = fake.messages.last_kwargs["messages"][0]
    assert sent["role"] == "user"
    assert sent["content"][0] == {"type": "text", "text": "¿qué ves?"}
    assert sent["content"][1] == {
        "type": "image",
        "source": {
            "type": "base64",
            "media_type": "image/png",
            "data": base64.b64encode(imagen).decode("ascii"),
        },
    }


async def test_generate_includes_system_prompt_when_set(patch_client):
    response = SimpleNamespace(content=[_text_block("ok")], stop_reason="end_turn")
    fake = patch_client(response)
    provider = AnthropicProvider(
        api_key="test-key", model="claude-sonnet-5", system_prompt="Eres JARVIS."
    )

    await provider.generate([Message(role="user", content="hola")])

    assert fake.messages.last_kwargs["system"] == "Eres JARVIS."
