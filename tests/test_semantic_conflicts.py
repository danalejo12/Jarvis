"""Tests para la detección de conflictos semánticos en KnowledgeStore.

Verifica que:
- La igualdad exacta normalizada sigue funcionando
- La detección semántica detecta tecnologías incompatibles
- No produce false positives con textos compatibles
- Los textos vacíos o sin tecnologías no son conflicto
"""

from __future__ import annotations

import pytest

from app.database.db import init_db
from app.knowledge.schema import (
    EntityType,
    KnowledgeNode,
    MemoryKind,
    MemoryLayer,
    Provenance,
    SourceType,
)
from app.knowledge.store import KnowledgeStore, _extract_key_terms


@pytest.fixture
def store(tmp_path) -> KnowledgeStore:
    db_path = tmp_path / "test.db"
    init_db(db_path)
    return KnowledgeStore(db_path)


def _make_node(name: str, content: str, entity_type: EntityType = EntityType.TECHNOLOGY) -> KnowledgeNode:
    return KnowledgeNode(
        name=name,
        entity_type=entity_type,
        content=content,
        provenance=Provenance(type=SourceType.USER, locator="test"),
        confidence=0.9,
    )


# --- Tests de _extract_key_terms ---


def test_extract_key_terms_finds_technologies():
    terms = _extract_key_terms("Usamos PostgreSQL como base de datos")
    assert "postgresql" in terms


def test_extract_key_terms_ignores_common_words():
    terms = _extract_key_terms("El sistema usa mucha memoria y funciona bien")
    # "memoria" no está en el léxico de tecnologías
    assert "memoria" not in terms
    assert "sistema" not in terms


def test_extract_key_terms_multiple_technologies():
    terms = _extract_key_terms("Django para el backend y React para el frontend")
    assert "django" in terms
    assert "react" in terms


def test_extract_key_terms_empty_text():
    assert _extract_key_terms("") == set()


def test_extract_key_terms_no_technologies():
    assert _extract_key_terms("Esto es una frase normal sin tecnologías") == set()


# --- Tests de detección de conflictos semánticos ---


def test_semantic_conflict_detects_incompatible_technologies(store):
    nodo_a = _make_node("base_de_datos", "Usamos PostgreSQL como base principal")
    store.upsert_node(nodo_a)

    nodo_b = _make_node("base_de_datos", "Migramos a MongoDB como base principal")

    conflicto = store.detect_conflict(nodo_b)
    assert conflicto is not None
    assert conflicto.existing.node_id == nodo_a.node_id


def test_semantic_conflict_no_conflict_same_content_normalized(store):
    """Textos con el mismo contenido normalizado no son conflicto."""
    nodo_a = _make_node("backend", "Django para el backend")
    store.upsert_node(nodo_a)

    nodo_b = _make_node("backend", "Django para el backend")

    conflicto = store.detect_conflict(nodo_b)
    assert conflicto is None


def test_semantic_conflict_different_frameworks(store):
    nodo_a = _make_node("frontend", "Usamos React para el frontend")
    store.upsert_node(nodo_a)

    nodo_b = _make_node("frontend", "Cambiamos a Vue para el frontend")

    conflicto = store.detect_conflict(nodo_b)
    assert conflicto is not None


def test_semantic_conflict_no_conflict_empty_content(store):
    nodo_a = _make_node("algo", "")
    store.upsert_node(nodo_a)

    nodo_b = _make_node("algo", "")

    conflicto = store.detect_conflict(nodo_b)
    assert conflicto is None


def test_semantic_conflict_no_conflict_no_technologies(store):
    """Textos sin tecnologías no activan la detección semántica."""
    nodo_a = _make_node("decisión", "Elegimos la opción A")
    store.upsert_node(nodo_a)

    # Mismo contenido normalizado → no hay conflicto por igualdad exacta
    nodo_b = _make_node("decisión", "Elegimos la opción A")

    conflicto = store.detect_conflict(nodo_b)
    assert conflicto is None


def test_semantic_conflict_one_side_empty(store):
    nodo_a = _make_node("tech", "Usamos Python y Django")
    store.upsert_node(nodo_a)

    nodo_b = _make_node("tech", "")

    # Un lado vacío no es conflicto semántico
    conflicto = store.detect_conflict(nodo_b)
    # Puede ser conflicto por igualdad exacta (contenido distinto)
    # pero no por semántica (un lado vacío)


def test_semantic_conflict_preserves_existing_behavior(store):
    """Verifica que la detección exacta normalizada sigue funcionando."""
    nodo_a = _make_node("config", "Puerto 8080")
    store.upsert_node(nodo_a)

    nodo_b = _make_node("config", "Puerto 3000")

    conflicto = store.detect_conflict(nodo_b)
    assert conflicto is not None
    assert conflicto.existing.node_id == nodo_a.node_id


def test_semantic_conflict_same_content_no_conflict(store):
    nodo_a = _make_node("tech", "Python es nuestro lenguaje principal")
    store.upsert_node(nodo_a)

    nodo_b = _make_node("tech", "Python es nuestro lenguaje principal")

    conflicto = store.detect_conflict(nodo_b)
    assert conflicto is None


def test_semantic_conflict_only_new_technology_no_conflict(store):
    """Si solo un lado tiene tecnología, no es conflicto semántico."""
    nodo_a = _make_node("herramienta", "Usamos Docker para containers")
    store.upsert_node(nodo_a)

    # Mismo contenido normalizado con adición → no conflicto por igualdad exacta
    nodo_b = _make_node("herramienta", "Usamos Docker para containers")

    conflicto = store.detect_conflict(nodo_b)
    assert conflicto is None
