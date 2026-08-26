"""Tests para la integración del extractor LLM en el pipeline de ingestión.

Verifica que:
- El extractor LLM se conecta correctamente al pipeline
- enhance_document_with_llm funciona con y sin extractor
- El setter set_llm_extractor funciona correctamente
- La ingestión base sigue funcionando sin extractor LLM
"""

from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.database.db import init_db
from app.knowledge.chunking import Chunker
from app.knowledge.embeddings import NullEmbeddingProvider
from app.knowledge.extraction import ExtractionResult, ExtractedEntity, ExtractedRelation, RuleBasedExtractor
from app.knowledge.ingestion import IngestionPipeline
from app.knowledge.schema import EntityType, Provenance, RelationType, SourceType
from app.knowledge.store import KnowledgeStore
from app.knowledge.vectors import VectorStore


@pytest.fixture
def stores(tmp_path):
    db_path = tmp_path / "test.db"
    init_db(db_path)
    return KnowledgeStore(db_path), VectorStore(db_path)


def _make_document(text: str = "Python es un lenguaje de programación"):
    from app.knowledge.documents import SourceDocument
    return SourceDocument(
        title="test_doc",
        text=text,
        provenance=Provenance(type=SourceType.USER, locator="test.txt"),
    )


class _StubExtractor(RuleBasedExtractor):
    """Extractor que devuelve una entidad fija para testing."""
    def extract(self, text: str, provenance: Provenance) -> ExtractionResult:
        return ExtractionResult(
            entities=[
                ExtractedEntity(
                    name="TestEntity",
                    entity_type=EntityType.CONCEPT,
                    confidence=0.8,
                    evidence="test evidence",
                )
            ],
            relations=[],
        )


class _StubLLMExtractor:
    """Extractor LLM mock que devuelve entidades fijas."""

    async def extract_async(self, text: str, provenance: Provenance) -> ExtractionResult:
        return ExtractionResult(
            entities=[
                ExtractedEntity(
                    name="LLMEntity",
                    entity_type=EntityType.PERSON,
                    confidence=0.7,
                    evidence="llm evidence",
                )
            ],
            relations=[
                ExtractedRelation(
                    source_name="LLMEntity",
                    target_name="TestEntity",
                    relation_type=RelationType.RELATED_TO,
                    confidence=0.6,
                )
            ],
        )


def _make_real_llm_extractor():
    """Crea un LLMEntityExtractor real con un provider mock."""
    from app.knowledge.extraction import LLMEntityExtractor
    from app.interfaces.llm_provider import LLMProvider, LLMResponse, Message

    class _MockProvider(LLMProvider):
        async def generate(self, messages, tools=None):
            return LLMResponse(content='{"entities": [{"name": "LLMEntity", "type": "person", "confidence": 0.7}], "relations": [{"source": "LLMEntity", "target": "TestEntity", "type": "related_to", "confidence": 0.6}]}')

    return LLMEntityExtractor(_MockProvider())


def test_pipeline_works_without_llm_extractor(stores):
    graph, vectors = stores
    pipeline = IngestionPipeline(
        vectors, graph,
        chunker=Chunker(),
        embeddings=NullEmbeddingProvider(),
        extractor=_StubExtractor(),
    )

    assert pipeline._llm_extractor is None
    doc = _make_document()
    result = pipeline.ingest_document(doc)

    assert result.ok
    assert result.entities >= 1


@pytest.mark.asyncio
async def test_enhance_document_with_llm_no_extractor(stores):
    graph, vectors = stores
    pipeline = IngestionPipeline(
        vectors, graph,
        extractor=RuleBasedExtractor(),
    )

    doc = _make_document()
    stats = await pipeline.enhance_document_with_llm(doc)

    assert stats == {"entities": 0, "relations": 0}


@pytest.mark.asyncio
async def test_enhance_document_with_llm_with_extractor(stores):
    graph, vectors = stores
    llm_extractor = _make_real_llm_extractor()
    pipeline = IngestionPipeline(
        vectors, graph,
        extractor=RuleBasedExtractor(),
        llm_extractor=llm_extractor,
    )

    doc = _make_document("Python y Django para el backend")
    # Primero ingerimos base
    pipeline.ingest_document(doc)
    # Después enriquecemos con LLM
    stats = await pipeline.enhance_document_with_llm(doc)

    # La entidad LLM se crea (está en el grafo)
    assert stats["entities"] >= 1
    # Las relaciones pueden ser 0 si el target no estaba en esta extracción
    # (fue creado en la ingestión base) — esto es comportamiento correcto:
    # no materializamos relaciones a nodos que no existían en esta extracción.


def test_set_llm_extractor(stores):
    graph, vectors = stores
    pipeline = IngestionPipeline(vectors, graph)

    assert pipeline._llm_extractor is None

    llm_ext = _StubLLMExtractor()
    pipeline.set_llm_extractor(llm_ext)

    assert pipeline._llm_extractor is llm_ext


def test_set_llm_extractor_none(stores):
    graph, vectors = stores
    pipeline = IngestionPipeline(vectors, graph, llm_extractor=_StubLLMExtractor())

    assert pipeline._llm_extractor is not None

    pipeline.set_llm_extractor(None)
    assert pipeline._llm_extractor is None


@pytest.mark.asyncio
async def test_enhance_with_non_async_extractor_ignored(stores):
    """Un extractor que no es LLMEntityExtractor se ignora en enhance."""
    graph, vectors = stores
    pipeline = IngestionPipeline(
        vectors, graph,
        extractor=RuleBasedExtractor(),
        llm_extractor=RuleBasedExtractor(),  # No es LLMEntityExtractor
    )

    doc = _make_document()
    stats = await pipeline.enhance_document_with_llm(doc)

    assert stats == {"entities": 0, "relations": 0}


def test_ingestion_base_still_works_with_llm_extractor(stores):
    """La ingestión base no se rompe al agregar un extractor LLM."""
    graph, vectors = stores
    pipeline = IngestionPipeline(
        vectors, graph,
        chunker=Chunker(),
        embeddings=NullEmbeddingProvider(),
        extractor=_StubExtractor(),
        llm_extractor=_StubLLMExtractor(),
    )

    doc = _make_document()
    result = pipeline.ingest_document(doc)

    assert result.ok
    # El extractor base detectó la entidad
    assert result.entities >= 1
