import json

import httpx
import pytest

from app.ai.providers.ollama_provider import OllamaProvider
from app.interfaces.llm_provider import Message, ToolCall, ToolResult


@pytest.mark.parametrize("url", ["https://remote.example/v1", "http://localhost.evil/v1",
                                    "http://user:pass@localhost/v1", "http://localhost/v1?proxy=x"])
def test_remote_ollama_rejected(url):
    with pytest.raises(ValueError):
        OllamaProvider("qwen3:0.6b", url)


async def test_native_tools_history_metrics_and_discovery():
    seen = []
    def handler(request):
        seen.append(request)
        if request.url.path == "/api/show":
            return httpx.Response(200, json={"capabilities": ["tools", "thinking"]})
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "qwen3:0.6b"}]})
        if not json.loads(request.content).get("tools"):
            return httpx.Response(200, json={"message": {"content": "4"}})
        return httpx.Response(200, json={"message": {"content": "", "tool_calls": [
            {"function": {"name": "sumar", "arguments": {"a": 2}}}]},
            "prompt_eval_count": 12, "eval_count": 8})
    provider = OllamaProvider("qwen3:0.6b", transport=httpx.MockTransport(handler))
    result = await provider.generate([Message("user", "suma")], tools=[
        {"name": "sumar", "description": "sumar", "input_schema": {"type": "object"}}])
    assert result.tool_calls[0].input == {"a": 2}
    payload = json.loads(seen[-1].content)
    assert payload["think"] is False and payload["options"]["num_ctx"] == 8192
    assert "tools" in payload
    assert provider.last_metrics["prompt_tokens"] == 12
    assert (await provider.available_models())[0]["name"] == "qwen3:0.6b"
    await provider.generate([Message("assistant", tool_calls=[ToolCall("a", "sumar", {"a": 2})]),
                             Message("user", tool_results=[ToolResult("a", "4", name="sumar")])])
    assert json.loads(seen[-1].content)["messages"][0]["tool_calls"][0]["function"]["arguments"] == {"a": 2}
    assert json.loads(seen[-1].content)["messages"][1]["tool_name"] == "sumar"


async def test_retries_bounded_and_streaming():
    calls = 0
    def handler(request):
        nonlocal calls
        calls += 1
        if request.url.path == "/api/show":
            return httpx.Response(200, json={"capabilities": []})
        payload = json.loads(request.content)
        if payload["stream"]:
            return httpx.Response(200, text='{"message":{"content":"Hola"}}\n{"done":true,"eval_count":1}\n')
        return httpx.Response(503)
    provider = OllamaProvider("qwen3:0.6b", retries=1, transport=httpx.MockTransport(handler))
    with pytest.raises(httpx.HTTPStatusError):
        await provider.generate([Message("user", "hola")])
    assert calls == 3
    assert [chunk async for chunk in provider.generate_stream([Message("user", "hola")])] == ["Hola"]


async def test_cloud_model_and_overlong_context_are_rejected():
    def cloud(request):
        return httpx.Response(200, json={"remote_host": "https://ollama.com"})
    provider = OllamaProvider("qwen3:cloud", transport=httpx.MockTransport(cloud))
    with pytest.raises(ValueError, match="cloud"):
        await provider.generate([Message("user", "dato privado")])
    provider = OllamaProvider("qwen3:0.6b", transport=httpx.MockTransport(
        lambda request: httpx.Response(200, json={"capabilities": []})))
    with pytest.raises(ValueError, match="demasiado largo"):
        await provider.generate([Message("user", " texto " * 20000)])
    with pytest.raises(ValueError, match="imágenes"):
        await provider.generate([Message("user", "foto", images=[b"png"])])


async def test_unsolicited_tools_cannot_execute():
    def handler(request):
        if request.url.path == "/api/show":
            return httpx.Response(200, json={"capabilities": ["tools"]})
        return httpx.Response(200, json={"message": {"tool_calls": [
            {"function": {"name": "borrar_archivo", "arguments": {}}}]}})
    provider = OllamaProvider("qwen3:0.6b", transport=httpx.MockTransport(handler))
    with pytest.raises(ValueError, match="no ofrecida"):
        await provider.generate([Message("user", "hola")])
