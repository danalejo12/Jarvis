"""Tests para la integración RAG en JarvisCore.

Verifica que:
- El retrieval automático se ejecuta antes de cada consulta al LLM
- La evidencia se inyecta correctamente en el contexto del usuario
- La CitationManager registra la evidencia usada
- Sin retriever, JarvisCore funciona igual que antes
- Fallos en el retrieval no tumban el loop de pensamiento
"""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from app.ai.context import ConversationContext
from app.ai.jarvis_core import JarvisCore
from app.database.db import init_db
from app.interfaces.llm_provider import LLMProvider, LLMResponse, Message
from app.interfaces.tool import RiskLevel, Tool, ToolResult
from app.knowledge.rag import CitationManager, EvidenceSet, Retriever


class _StubProvider(LLMProvider):
    def __init__(self, responses: list[LLMResponse]) -> None:
        self._responses = list(responses)
        self.calls: list[list[Message]] = []

    async def generate(
        self, messages: list[Message], tools: list[dict[str, Any]] | None = None
    ) -> LLMResponse:
        self.calls.append(messages)
        return self._responses.pop(0)


@pytest.fixture
def context(tmp_path) -> ConversationContext:
    db_path = tmp_path / "jarvis.db"
    init_db(db_path)
    return ConversationContext(db_path)


def _make_retriever_mock(evidence_set: EvidenceSet | None = None) -> MagicMock:
    retriever = MagicMock(spec=Retriever)
    if evidence_set is None:
        evidence_set = EvidenceSet(query="test")
    retriever.retrieve.return_value = evidence_set
    return retriever


def _make_citations() -> CitationManager:
    return CitationManager()


# --- Tests de inject_context ---


def test_inject_context_empty_block_returns_original():
    from app.knowledge.rag_integration import inject_context

    result = inject_context("¿Qué hora es?", "")
    assert result == "¿Qué hora es?"


def test_inject_context_with_evidence_block():
    from app.knowledge.rag_integration import inject_context

    context_block = "Evidencia recuperada de la memoria de JARVIS:\n[1] test.md"
    result = inject_context("¿Qué es JARVIS?", context_block)

    assert "¿Qué es JARVIS?" in result
    assert "CONTEXTO DE MEMORIA" in result
    assert "test.md" in result
    assert "Usá esta información" in result


def test_inject_context_preserves_original_message():
    from app.knowledge.rag_integration import inject_context

    original = "Mensaje original del usuario"
    result = inject_context(original, "bloque de contexto")
    assert result.startswith(original)


# --- Tests de build_rag_context ---


def test_build_rag_context_returns_empty_when_no_evidence():
    from app.knowledge.rag_integration import build_rag_context

    retriever = _make_retriever_mock(EvidenceSet(query="nada"))
    citations = _make_citations()

    context_block, evidence_set = build_rag_context(retriever, citations, "pregunta vacía")

    assert context_block == ""
    assert evidence_set.is_empty
    retriever.retrieve.assert_called_once()


def test_build_rag_context_returns_formatted_evidence():
    from app.knowledge.rag_integration import build_rag_context
    from app.knowledge.schema import Provenance, SourceType

    evidence = EvidenceSet(
        query="test",
        evidences=[
            MagicMock(
                text="JARVIS usa Python",
                provenance=Provenance(type=SourceType.USER, locator="test.md"),
                lane=MagicMock(value="vector"),
                raw_score=0.9,
                confidence=0.85,
                section="",
                document_id="",
                node_id="",
            )
        ],
    )
    retriever = _make_retriever_mock(evidence)
    citations = _make_citations()

    context_block, evidence_set = build_rag_context(retriever, citations, "¿Qué usa JARVIS?")

    assert context_block != ""
    assert not evidence_set.is_empty
    assert len(citations.history()) == 1


def test_build_rag_context_records_in_citations():
    from app.knowledge.rag_integration import build_rag_context

    retriever = _make_retriever_mock(EvidenceSet(query="test"))
    citations = _make_citations()

    build_rag_context(retriever, citations, "pregunta")

    assert len(citations.history()) == 1
    assert citations.last is not None
    assert citations.last.query == "test"


def test_build_rag_context_handles_retriever_exception():
    from app.knowledge.rag_integration import build_rag_context

    retriever = MagicMock(spec=Retriever)
    retriever.retrieve.side_effect = RuntimeError("fallo de red")
    citations = _make_citations()

    context_block, evidence_set = build_rag_context(retriever, citations, "pregunta")

    assert context_block == ""
    assert evidence_set.is_empty
    assert len(citations.history()) == 1


# --- Tests de JarvisCore con RAG ---


@pytest.mark.asyncio
async def test_jarvis_core_without_retriever_works_normally(context):
    provider = _StubProvider([LLMResponse(content="Respuesta normal")])
    core = JarvisCore(provider, context)

    result = await core.think("Hola")

    assert result == "Respuesta normal"
    # El mensaje del usuario no debe tener contexto inyectado
    assert context.messages[0].content == "Hola"


@pytest.mark.asyncio
async def test_jarvis_core_with_retriever_injects_context(context):
    from app.knowledge.schema import Provenance, SourceType

    evidence = EvidenceSet(
        query="proyecto JARVIS",
        evidences=[
            MagicMock(
                text="JARVIS es un asistente personal",
                provenance=Provenance(type=SourceType.USER, locator="notas/proyecto.md"),
                lane=MagicMock(value="vector"),
                raw_score=0.9,
                confidence=0.9,
                section="",
                document_id="",
                node_id="",
            )
        ],
    )
    retriever = _make_retriever_mock(evidence)
    citations = _make_citations()
    provider = _StubProvider([LLMResponse(content="JARVIS es un asistente")])
    core = JarvisCore(provider, context, retriever=retriever, citations=citations)

    result = await core.think("¿Qué es JARVIS?")

    assert result == "JARVIS es un asistente"
    # El mensaje del usuario debe tener contexto inyectado
    user_msg = context.messages[0].content
    assert "CONTEXTO DE MEMORIA" in user_msg
    assert "JARVIS es un asistente personal" in user_msg
    assert "¿Qué es JARVIS?" in user_msg
    # La evidencia debe haberse registrado en citations
    assert len(citations.history()) == 1


@pytest.mark.asyncio
async def test_jarvis_core_rag_empty_evidence_no_injection(context):
    retriever = _make_retriever_mock(EvidenceSet(query="nada"))
    citations = _make_citations()
    provider = _StubProvider([LLMResponse(content="No sé")])
    core = JarvisCore(provider, context, retriever=retriever, citations=citations)

    result = await core.think("Algo que no tengo")

    assert result == "No sé"
    # Sin evidencia, el mensaje del usuario no debe tener contexto inyectado
    assert context.messages[0].content == "Algo que no tengo"


@pytest.mark.asyncio
async def test_jarvis_core_rag_with_tool_calling(context):
    from app.knowledge.schema import Provenance, SourceType

    evidence = EvidenceSet(
        query="estado del sistema",
        evidences=[
            MagicMock(
                text="CPU al 50%",
                provenance=Provenance(type=SourceType.USER, locator="sistema.md"),
                lane=MagicMock(value="vector"),
                raw_score=0.8,
                confidence=0.85,
                section="",
                document_id="",
                node_id="",
            )
        ],
    )
    retriever = _make_retriever_mock(evidence)
    citations = _make_citations()

    from app.interfaces.tool import RiskLevel, Tool, ToolResult

    class _EchoTool(Tool):
        name = "echo"
        description = "Devuelve texto"
        risk_level = RiskLevel.SAFE
        input_schema = {"type": "object", "properties": {"text": {"type": "string"}}}

        async def execute(self, **kwargs: Any) -> ToolResult:
            return ToolResult(success=True, output=kwargs.get("text", ""))

    from app.interfaces.llm_provider import ToolCall

    tool_call = ToolCall(id="c1", name="echo", input={"text": "ping"})
    provider = _StubProvider([
        LLMResponse(content="", tool_calls=[tool_call]),
        LLMResponse(content="Echo: ping"),
    ])
    core = JarvisCore(provider, context, tools={"echo": _EchoTool()},
                       retriever=retriever, citations=citations)

    result = await core.think("Hacé echo ping")

    assert result == "Echo: ping"
    # La evidencia se registró
    assert len(citations.history()) == 1


@pytest.mark.asyncio
async def test_jarvis_core_retriever_exception_does_not_crash(context):
    retriever = MagicMock(spec=Retriever)
    retriever.retrieve.side_effect = RuntimeError("fallo")
    citations = _make_citations()
    provider = _StubProvider([LLMResponse(content="Sigo funcionando")])
    core = JarvisCore(provider, context, retriever=retriever, citations=citations)

    result = await core.think("Test con error")

    assert result == "Sigo funcionando"
    # El mensaje del usuario no debe tener contexto inyectado (fallo en retrieve)
    assert context.messages[0].content == "Test con error"
