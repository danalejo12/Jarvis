"""Capa de conocimiento de JARVIS (Second Brain — Fase 1).

Define el vocabulario tipado con el que JARVIS representa lo que sabe:
entidades, relaciones, confianza y procedencia. Es deliberadamente
independiente de cómo se persiste (`app/knowledge/store.py`) y de dónde
salió el dato (vault, documento, web, código) — igual que
`app/interfaces/tool.py` define el contrato de una tool sin saber nada de
quién la ejecuta.
"""

from app.knowledge.schema import (
    ConflictReport,
    EntityType,
    KnowledgeNode,
    MemoryKind,
    MemoryLayer,
    Provenance,
    Relationship,
    RelationType,
    SourceType,
)

__all__ = [
    "ConflictReport",
    "EntityType",
    "KnowledgeNode",
    "MemoryKind",
    "MemoryLayer",
    "Provenance",
    "Relationship",
    "RelationType",
    "SourceType",
]
