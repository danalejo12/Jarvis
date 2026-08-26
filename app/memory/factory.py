"""Construcción de la capa de memoria.

Mismo patrón que `app/security/factory.py`, `app/voice/factory.py` y
`app/automation/factory.py`: las clases de dominio no saben nada de
`Settings`, y este módulo es el único que traduce configuración a objetos.

`init_db()` se llama acá y es idempotente: garantiza que las tablas del
grafo existan aunque el llamador no haya pasado por `main()` (una
automatización, un test, un agente delegado). Sin esto, un `KnowledgeStore`
sobre una base sin migrar fallaría con "no such table" en el primer uso, y
el error aparecería lejos de su causa.
"""

from __future__ import annotations

from app.core.config import Settings
from app.core.logging_setup import get_logger
from app.database.db import init_db
from app.knowledge.store import KnowledgeStore
from app.memory.engine import MemoryEngine
from app.memory.projects import ProjectMemory
from app.memory.vault import ObsidianVault

log = get_logger("memory_factory")


def build_knowledge_store(settings: Settings) -> KnowledgeStore:
    init_db(settings.database_path)
    return KnowledgeStore(settings.database_path)


def build_memory_engine(settings: Settings, vault: ObsidianVault) -> MemoryEngine:
    """Motor de memoria listo para usar.

    La búsqueda semántica se activa solo con `MEMORY_SEMANTIC_ENABLED=true`:
    cargar el modelo de embeddings cuesta cientos de MB y varios segundos de
    arranque, y JARVIS tiene que poder iniciar sin eso. Si se pide y no está
    instalado `sentence-transformers`, se registra y se sigue con búsqueda
    por palabra clave — degradar es un modo de operación legítimo, no un
    fallo que deba tumbar el arranque.
    """
    engine = MemoryEngine(vault, build_knowledge_store(settings))
    if settings.memory_semantic_enabled:
        if engine.enable_semantic():
            log.info("[Memory] Búsqueda semántica activa.")
        else:
            log.warning(
                "[Memory] MEMORY_SEMANTIC_ENABLED=true pero sentence-transformers "
                "no está disponible — sigo con búsqueda por palabra clave."
            )
    return engine


def build_project_memory(settings: Settings, vault: ObsidianVault) -> ProjectMemory:
    return ProjectMemory(vault, build_knowledge_store(settings))
