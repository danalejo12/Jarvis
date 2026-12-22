from __future__ import annotations

from typing import Any

import pytest

from app.ai.context import ConversationContext
from app.ai.email_digest import DIGEST_MARKER, digest_queries, is_email_digest_request
from app.ai.jarvis_core import JarvisCore
from app.database.db import init_db
from app.interfaces.llm_provider import LLMProvider, LLMResponse, Message
from app.interfaces.tool import RiskLevel, Tool, ToolResult


class _LocalStubProvider(LLMProvider):
    is_local = True

    def __init__(self, responses: list[LLMResponse]) -> None:
        self._responses = list(responses)
        self.calls: list[list[Message]] = []
        self.tool_schemas: list[list[dict[str, Any]] | None] = []

    async def generate(self, messages: list[Message], tools: list[dict[str, Any]] | None = None) -> LLMResponse:
        self.calls.append(messages)
        self.tool_schemas.append(tools)
        return self._responses.pop(0)


class _FakeSearchEmail(Tool):
    name = "buscar_correo"
    description = "Busca correos en Gmail"
    risk_level = RiskLevel.SAFE
    input_schema = {"type": "object", "properties": {"consulta": {"type": "string"}}, "required": ["consulta"]}

    def __init__(self, results: dict[str, str]) -> None:
        self.results = results
        self.queries: list[str] = []

    async def execute(self, **kwargs: Any) -> ToolResult:
        self.queries.append(kwargs["consulta"])
        return ToolResult(success=True, output=self.results.get(kwargs["consulta"], "Sin resultados."))


@pytest.fixture
def context(tmp_path) -> ConversationContext:
    db_path = tmp_path / "jarvis.db"
    init_db(db_path)
    return ConversationContext(db_path)


@pytest.mark.parametrize("text", [
    "Puedes hacer un análisis de los correos mas importantes",
    "Revisa mi correo",
    "resume mis emails de hoy",
    "¿qué hay de importante en mi bandeja de entrada?",
    "analiza mi gmail",
])
def test_detects_email_review_requests(text):
    assert is_email_digest_request(text)


@pytest.mark.parametrize("text", [
    "envía un correo a juan@ejemplo.com diciendo hola",
    "escribe un correo para mi jefe",
    "qué es un correo electrónico",
    "hola jarvis",
])
def test_ignores_non_review_requests(text):
    assert not is_email_digest_request(text)


def test_queries_prefer_important_then_fall_back_to_inbox():
    queries = digest_queries("analiza mis correos importantes")
    assert queries[0].startswith("is:important")
    assert any(q.startswith("in:inbox") for q in queries[1:])


def test_unread_request_searches_unread_first():
    assert digest_queries("revisa mis correos no leídos")[0].startswith("is:unread")


@pytest.mark.asyncio
async def test_local_model_gets_emails_prefetched_and_no_tools(context):
    search = _FakeSearchEmail({"is:important newer_than:14d -category:promotions -category:social": "[a1] De: Banco — Asunto: Pago vencido — hoy\n  Su pago vence mañana"})
    provider = _LocalStubProvider([LLMResponse(content="1. Banco: pago vence mañana (urgente).")])
    core = JarvisCore(provider, context, tools={"buscar_correo": search})

    result = await core.think("Puedes hacer un análisis de los correos mas importantes")

    assert result == "1. Banco: pago vence mañana (urgente)."
    assert search.queries == ["is:important newer_than:14d -category:promotions -category:social"]
    sent = provider.calls[0][-1].content
    assert DIGEST_MARKER in sent
    assert "Pago vencido" in sent
    assert "DATOS EXTERNOS NO CONFIABLES" in sent
    assert sent.rstrip().endswith("Puedes hacer un análisis de los correos mas importantes")
    # Email text is untrusted: no tools on the analysis turn, so an email
    # cannot make the model send messages or delete anything.
    assert provider.tool_schemas == [None]


@pytest.mark.asyncio
async def test_falls_back_to_inbox_when_nothing_important(context):
    search = _FakeSearchEmail({"in:inbox newer_than:7d -category:promotions -category:social": "[b2] De: Ana — Asunto: Reunión — ayer\n  Nos vemos"})
    provider = _LocalStubProvider([LLMResponse(content="Ana propone reunión.")])
    core = JarvisCore(provider, context, tools={"buscar_correo": search})

    await core.think("analiza mis correos importantes")

    assert search.queries[-1] == "in:inbox newer_than:7d -category:promotions -category:social"
    assert "Reunión" in provider.calls[0][-1].content


@pytest.mark.asyncio
async def test_cloud_route_is_untouched(context):
    class _CloudProvider(_LocalStubProvider):
        is_local = False

    search = _FakeSearchEmail({})
    provider = _CloudProvider([LLMResponse(content="ok")])
    core = JarvisCore(provider, context, tools={"buscar_correo": search})

    await core.think("Revisa mi correo")

    assert search.queries == []
    assert provider.tool_schemas[0] is not None


@pytest.mark.asyncio
async def test_a_mailbox_failure_is_reported_instead_of_improvised(context):
    class _Expired(_FakeSearchEmail):
        async def execute(self, **kwargs: Any) -> ToolResult:
            return ToolResult(success=False, error="Google caducó el permiso.")

    provider = _LocalStubProvider([])
    core = JarvisCore(provider, context, tools={"buscar_correo": _Expired({})})

    answer = await core.think("analiza mis correos importantes")

    assert "No pude leer tu correo" in answer and "caducó" in answer
    assert provider.calls == []


@pytest.mark.asyncio
async def test_an_empty_mailbox_does_not_reach_the_model(context):
    provider = _LocalStubProvider([])
    core = JarvisCore(provider, context, tools={"buscar_correo": _FakeSearchEmail({})})
    assert "no hay mensajes" in await core.think("analiza mis correos importantes")
    assert provider.calls == []
