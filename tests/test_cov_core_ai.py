"""Cobertura de ramas residuales de app/ai/* (sin llamar APIs reales)."""
from __future__ import annotations

import asyncio
import builtins
import importlib
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from app.ai import cost_tracker as cost_mod
from app.ai import headroom_compression as hc
from app.ai.context import ConversationContext
from app.ai.jarvis_core import MAX_TOOL_ITERATIONS, MENSAJE_RESPUESTA_VACIA, JarvisCore
from app.ai.providers import factory as pfactory
from app.ai.providers.anthropic_provider import AnthropicProvider
from app.ai.providers.google_provider import GoogleProvider
from app.ai.providers.openai_compatible_provider import OpenAICompatibleProvider
from app.ai.routing import router as router_mod
from app.ai.routing.capabilities import get_capability
from app.ai.routing.errors import ProviderUnavailableError
from app.ai.routing.router import MAX_PROVIDER_ATTEMPTS, ModelRouter
from app.ai.routing.task_types import TaskType, classify_task_from_messages
from app.database.db import init_db
from app.interfaces.llm_provider import LLMProvider, LLMResponse, Message, ToolCall, ToolResult


# ======================================================================= cost_tracker
def test_cost_tracker_persiste_y_recarga(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    t = cost_mod.CostTracker()
    assert t.get_usage() == {}
    t.record_request("anthropic", 1_000_000, 0, 1.0)
    t.record_request("anthropic", 0, 0, 3.0, is_error=True)  # proveedor ya existente
    u = t.get_usage("anthropic")["anthropic"]
    assert u.requests == 2 and u.errors == 1
    t.persist()
    archivo = tmp_path / "data" / "cost_history.json"
    guardado = json.loads(archivo.read_text(encoding="utf-8"))
    assert guardado["anthropic"]["requests"] == 2

    t2 = cost_mod.CostTracker()
    u2 = t2.get_usage("anthropic")["anthropic"]
    assert u2.requests == 2 and u2.errors == 1
    assert u2.estimated_cost_usd == pytest.approx(u.estimated_cost_usd)


def test_cost_tracker_historial_corrupto_y_sin_ruta(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "cost_history.json").write_text("{no json", encoding="utf-8")
    t = cost_mod.CostTracker()
    assert t.get_usage() == {}
    t._persist_path = None
    t.persist()  # no-op sin ruta
    t._load_history()  # no-op sin ruta
    assert t.get_usage() == {}


# ======================================================================= headroom
def test_headroom_no_instalado_por_importerror(monkeypatch: pytest.MonkeyPatch) -> None:
    real_import = builtins.__import__

    def _fake_import(name: str, *a: Any, **k: Any) -> Any:
        if name == "headroom":
            raise ImportError("no headroom")
        return real_import(name, *a, **k)

    original = hc._HEADROOM_AVAILABLE
    monkeypatch.setattr(builtins, "__import__", _fake_import)
    try:
        importlib.reload(hc)
        assert hc._HEADROOM_AVAILABLE is False
        msgs = [Message(role="user", content=str(i)) for i in range(5)]
        assert hc.compress_context(msgs) is msgs
    finally:
        monkeypatch.setattr(builtins, "__import__", real_import)
        importlib.reload(hc)
    assert hc._HEADROOM_AVAILABLE is original


def test_dict_to_message_partes_de_texto() -> None:
    m = hc._dict_to_message(
        {
            "role": "user",
            "content": [
                "hola",
                {"text": "mundo"},
                {"type": "otro"},  # ni tool_result, ni str, ni text: se ignora
                {"type": "tool_result", "tool_use_id": "t1", "content": "r", "is_error": True},
            ],
        }
    )
    assert m.content == "hola\nmundo"
    assert m.tool_results[0].tool_call_id == "t1" and m.tool_results[0].is_error


# ======================================================================= jarvis_core
class _SeqProvider(LLMProvider):
    def __init__(self, responses: list[LLMResponse]) -> None:
        self._responses = list(responses)

    async def generate(self, messages: list[Message], tools: list[dict[str, Any]] | None = None) -> LLMResponse:
        return self._responses.pop(0) if len(self._responses) > 1 else self._responses[0]


@pytest.fixture
def ctx(tmp_path: Path) -> ConversationContext:
    db = tmp_path / "j.db"
    init_db(db)
    return ConversationContext(db)


async def test_core_con_headroom_llama_compress(ctx: ConversationContext, monkeypatch: pytest.MonkeyPatch) -> None:
    llamadas: list[str] = []

    def _fake_compress(messages: list[Message], model: str = "x") -> list[Message]:
        llamadas.append(model)
        return messages

    monkeypatch.setattr("app.ai.jarvis_core.compress_context", _fake_compress)
    core = JarvisCore(_SeqProvider([LLMResponse(content="ok")]), ctx, headroom_enabled=True, model_name="m1")
    assert await core.think("hola") == "ok"
    assert llamadas == ["m1"]


async def test_core_respuesta_vacia(ctx: ConversationContext) -> None:
    core = JarvisCore(_SeqProvider([LLMResponse(content="")]), ctx)
    assert await core.think("hola") == MENSAJE_RESPUESTA_VACIA
    assert ctx.messages[-1].content == MENSAJE_RESPUESTA_VACIA


async def test_core_limite_de_iteraciones(ctx: ConversationContext) -> None:
    resp = LLMResponse(content="sigo", tool_calls=[ToolCall(id="c", name="inexistente", input={})])
    core = JarvisCore(_SeqProvider([resp]), ctx)
    ejecutadas: list[str] = []

    async def _exec(call: ToolCall) -> ToolResult:
        ejecutadas.append(call.name)
        return ToolResult(tool_call_id=call.id, content="r", name=call.name)

    core._execute_tool = _exec  # type: ignore[method-assign]
    # Al agotar los pasos hace una última llamada SIN tools para cerrar.
    reply = await core.think("hola")
    # El proveedor sigue proponiendo tools incluso en el cierre sin tools:
    # se conservan los resultados, sin presentar esa propuesta como respuesta.
    assert "inexistente (resultado):\nr" in reply
    assert "no puedo confirmar" in reply
    assert len(ejecutadas) == MAX_TOOL_ITERATIONS
    assert ctx.messages[-1].content == reply and not ctx.messages[-1].tool_calls


async def test_execute_tools_excepcion_generica_y_cancelacion(ctx: ConversationContext) -> None:
    core = JarvisCore(_SeqProvider([LLMResponse(content="x")]), ctx)

    async def _boom(call: ToolCall) -> ToolResult:
        raise RuntimeError("explotó")

    core._execute_tool = _boom  # type: ignore[method-assign]
    res = await core._execute_tools([ToolCall(id="a", name="t", input={}), ToolCall(id="b", name="u", input={})])
    assert [r.tool_call_id for r in res] == ["a", "b"]
    assert all(r.is_error and "explotó" in r.content for r in res)

    async def _cancel(call: ToolCall) -> ToolResult:
        raise asyncio.CancelledError()

    core._execute_tool = _cancel  # type: ignore[method-assign]
    with pytest.raises(asyncio.CancelledError):
        await core._execute_tools([ToolCall(id="a", name="t", input={})])


# ======================================================================= providers
class _AnthropicMessages:
    def __init__(self, response: Any) -> None:
        self.response = response
        self.kwargs: dict[str, Any] = {}

    async def create(self, **kwargs: Any) -> Any:
        self.kwargs = kwargs
        return self.response


async def test_anthropic_ignora_bloques_desconocidos() -> None:
    p = AnthropicProvider(api_key="k", model="m")
    fake = _AnthropicMessages(
        SimpleNamespace(
            content=[
                SimpleNamespace(type="thinking"),
                SimpleNamespace(type="text", text="hola"),
            ],
            stop_reason=None,
        )
    )
    p._client = SimpleNamespace(messages=fake)
    r = await p.generate([Message(role="user", content="x")])
    assert r.content == "hola" and r.tool_calls == [] and r.stop_reason == "end_turn"


def test_anthropic_tool_calls_con_texto_e_imagen_sin_texto() -> None:
    m = AnthropicProvider._to_anthropic_message(
        Message(role="assistant", content="pienso", tool_calls=[ToolCall(id="1", name="t", input={})])
    )
    assert m["content"][0] == {"type": "text", "text": "pienso"}
    assert m["content"][1]["type"] == "tool_use"
    img = AnthropicProvider._to_anthropic_message(Message(role="user", content="", images=[b"\x89PNG"]))
    assert len(img["content"]) == 1 and img["content"][0]["type"] == "image"


async def test_google_parte_sin_texto_ni_funcion(monkeypatch: pytest.MonkeyPatch) -> None:
    resp = SimpleNamespace(
        candidates=[
            SimpleNamespace(
                content=SimpleNamespace(
                    parts=[
                        SimpleNamespace(text=None, function_call=None, thought_signature=None),
                        SimpleNamespace(text="hola", function_call=None, thought_signature=None),
                    ]
                ),
                finish_reason=None,
            )
        ]
    )

    class _Models:
        async def generate_content(self, **kwargs: Any) -> Any:
            return resp

    p = GoogleProvider.__new__(GoogleProvider)
    p._client = SimpleNamespace(aio=SimpleNamespace(models=_Models()))
    p._model, p._system_prompt, p._max_output_tokens = "m", None, 10
    r = await p.generate([Message(role="user", content="x")])
    assert r.content == "hola" and r.tool_calls == [] and r.stop_reason == "STOP"


def test_google_contenidos_con_texto_y_vacio() -> None:
    c = GoogleProvider._to_gemini_content(
        Message(role="assistant", content="pienso", tool_calls=[ToolCall(id="1", name="t", input={})])
    )
    assert c.role == "model" and c.parts[0].text == "pienso" and c.parts[1].function_call.name == "t"
    vacio = GoogleProvider._to_gemini_content(Message(role="user", content=""))
    assert len(vacio.parts) == 1 and vacio.parts[0].text == ""


def test_openai_imagen_sin_texto() -> None:
    out = OpenAICompatibleProvider._to_openai_messages(Message(role="user", content="", images=[b"abc"]))
    assert len(out[0]["content"]) == 1
    assert out[0]["content"][0]["image_url"]["url"].startswith("data:image/png;base64,")


def test_build_provider_desconocido() -> None:
    with pytest.raises(ValueError, match="desconocido"):
        pfactory._build_provider("xyz", "k", "m", SimpleNamespace(), None)  # type: ignore[arg-type]


# ======================================================================= routing
class _Fail(LLMProvider):
    def __init__(self) -> None:
        self.calls = 0

    async def generate(self, messages: list[Message], tools: list[dict[str, Any]] | None = None) -> LLMResponse:
        self.calls += 1
        raise RuntimeError("503 unavailable")


async def test_router_corta_en_max_provider_attempts(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(router_mod, "_BASE_BACKOFF_S", 0.0)
    proveedores = {f"p{i}": _Fail() for i in range(MAX_PROVIDER_ATTEMPTS + 2)}
    router = ModelRouter(proveedores, primary="p0", cost_mode="any")
    with pytest.raises(ProviderUnavailableError, match=f"intentos={MAX_PROVIDER_ATTEMPTS}"):
        await router.generate([Message(role="user", content="hola")])
    assert sum(1 for p in proveedores.values() if p.calls) == MAX_PROVIDER_ATTEMPTS


def test_router_score_por_capacidad() -> None:
    router = ModelRouter({"google": _Fail()}, primary="google", cost_mode="any")
    google, anthropic, ollama = get_capability("google"), get_capability("anthropic"), get_capability("ollama")
    assert router._score("desconocido", None, TaskType.CODING) == 5.0
    assert router._score("groq", google, TaskType.CODING) == 8.0
    assert router._score("groq", google, TaskType.REASONING) == 5.0
    assert router._score("x", anthropic, TaskType.REASONING) == 8.0
    assert router._score("google", google, TaskType.TOOL_USE) == 12.0
    assert router._score("x", ollama, TaskType.AGENTIC) == 5.0


def test_classify_salta_mensajes_de_usuario_vacios() -> None:
    msgs = [Message(role="user", content="hola"), Message(role="user", content="")]
    assert classify_task_from_messages(msgs) == TaskType.FAST_RESPONSE
    msgs_codigo = [Message(role="user", content="escribe una función en python"), Message(role="user", content="")]
    assert classify_task_from_messages(msgs_codigo) == TaskType.CODING
