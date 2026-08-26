"""Ensamblado de la capa de conocimiento.

Un único objeto con las piezas ya cableadas entre sí, para que `main.py`, el
registro de tools y los tests construyan lo mismo de una sola forma. Mismo
rol que `app/security/factory.py` para la capa de seguridad: las clases de
dominio no conocen `Settings`, y este módulo es el único traductor.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.core.config import Settings
from app.core.logging_setup import get_logger
from app.database.db import init_db
from app.knowledge.chunking import Chunker
from app.knowledge.embeddings import EmbeddingProvider, build_embedding_provider
from app.knowledge.extraction import EntityExtractor, RuleBasedExtractor
from app.knowledge.ingestion import IngestionPipeline
from app.knowledge.rag import CitationManager, Retriever
from app.knowledge.schema import EntityType
from app.knowledge.store import KnowledgeStore
from app.knowledge.vectors import VectorStore
from app.memory.engine import MemoryEngine
from app.memory.projects import ProjectMemory
from app.memory.vault import ObsidianVault

log = get_logger("knowledge_services")


@dataclass
class KnowledgeServices:
    """Todas las piezas del Second Brain, ya conectadas."""

    graph: KnowledgeStore
    vectors: VectorStore
    pipeline: IngestionPipeline
    retriever: Retriever
    citations: CitationManager
    memory: MemoryEngine
    projects: ProjectMemory
    embeddings: EmbeddingProvider
    llm_extractor: EntityExtractor | None = None

    @property
    def vector_search_available(self) -> bool:
        return self.retriever.vector_search_available

    def status(self) -> dict[str, Any]:
        """Estado real de la capa de conocimiento, para el panel de estado y
        la tool `estado_jarvis`. Ningún número se estima."""
        estado = self.pipeline.stats()
        estado["vector_search_available"] = self.vector_search_available
        if not self.embeddings.available:
            razon = getattr(self.embeddings, "reason", "") or getattr(
                self.embeddings, "failure_reason", ""
            )
            estado["embeddings_reason"] = razon or "sin proveedor de embeddings"
        return estado


def build_knowledge_services(
    settings: Settings, vault: ObsidianVault, event_bus: Any | None = None,
    llm_provider: Any | None = None,
) -> KnowledgeServices:
    """Construye la capa de conocimiento desde la configuración.

    `init_db()` es idempotente y se llama acá para que cualquier camino de
    arranque —GUI, consola, automatización, tarea de agente— encuentre las
    tablas creadas sin depender de que alguien haya pasado por `main()`.

    `llm_provider` es opcional: si se pasa, se crea un `LLMEntityExtractor`
    que enriquece la extracción de entidades con el LLM para documentos
    nuevos. Sin provider, solo se usa el extractor rule-based (que no
    necesita red ni costo).
    """
    init_db(settings.database_path)

    graph = KnowledgeStore(settings.database_path)
    vectors = VectorStore(settings.database_path)
    embeddings = build_embedding_provider(settings.memory_semantic_enabled)

    if settings.memory_semantic_enabled and not embeddings.available:
        log.warning(
            "[Knowledge] MEMORY_SEMANTIC_ENABLED=true pero no hay embeddings disponibles "
            "(%s) — la búsqueda vectorial queda deshabilitada y el RAG usa palabra clave "
            "y grafo.",
            getattr(embeddings, "reason", "motivo desconocido"),
        )

    projects = ProjectMemory(vault, graph)
    memory = MemoryEngine(vault, graph)

    # Los proyectos ya conocidos se le pasan al extractor como entidades
    # adicionales: así "InterSoft usa Django" en un documento crea la
    # relación real en vez de perderse porque "InterSoft" no está en el
    # léxico de tecnologías.
    extractor = RuleBasedExtractor(
        extra_entities={nombre: EntityType.PROJECT for nombre in projects.list_projects()}
    )

    # Second Brain (Fase 2 — Extracción LLM): si hay un proveedor LLM
    # disponible, se crea un extractor LLM que complementa al rule-based.
    llm_extractor = None
    if llm_provider is not None:
        from app.knowledge.extraction import LLMEntityExtractor
        llm_extractor = LLMEntityExtractor(llm_provider)

    pipeline = IngestionPipeline(
        vectors,
        graph,
        chunker=Chunker(),
        embeddings=embeddings,
        extractor=extractor,
        llm_extractor=llm_extractor,
        event_bus=event_bus,
    )
    retriever = Retriever(vectors, graph, embeddings=embeddings, memory_engine=memory)

    return KnowledgeServices(
        graph=graph,
        vectors=vectors,
        pipeline=pipeline,
        retriever=retriever,
        citations=CitationManager(),
        memory=memory,
        projects=projects,
        embeddings=embeddings,
        llm_extractor=llm_extractor,
    )
