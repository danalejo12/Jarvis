"""Persistencia del grafo de conocimiento sobre SQLite.

Por qué SQLite y no una base de grafos: JARVIS ya tiene SQLite cableado
(`app/database/db.py`), corre offline-first en la máquina del usuario, y el
volumen realista de un Second Brain personal —decenas de miles de nodos—
entra sin despeinarse en índices B-tree. Meter Neo4j sería agregar un
servicio que hay que instalar, arrancar y mantener para resolver un problema
que todavía no existe. Si algún día existe, `KnowledgeStore` es la única
clase que hay que reimplementar: nadie más habla SQL.

El store **no decide** qué hacer ante un conflicto: lo detecta y lo reporta.
La decisión es del usuario (sección 24 de la especificación).
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Iterable

import re

from app.core.logging_setup import get_logger
from app.database.db import connect
from app.knowledge.schema import (
    ConflictReport,
    EntityType,
    KnowledgeNode,
    MemoryLayer,
    RelationType,
    Relationship,
)

# Léxico de tecnologías para extracción de términos clave y detección de
# conflictos semánticos. Mismas categorías que extraction.TECHNOLOGY_LEXICON
# pero organizadas para comparación por dominio.
_TECH_CATEGORIES: dict[str, tuple[str, ...]] = {
    "database": (
        "postgresql", "mysql", "mongodb", "sqlite", "redis", "elasticsearch",
        "cassandra", "mariadb", "neo4j", "dynamodb", "supabase", "firebase",
        "chromadb", "pinecone", "qdrant", "weaviate", "faiss",
    ),
    "language": (
        "python", "javascript", "typescript", "java", "go", "rust", "c#",
        "c++", "ruby", "php", "kotlin", "swift", "sql", "bash", "powershell",
    ),
    "backend_framework": (
        "django", "flask", "fastapi", "express", "spring", "laravel", "rails",
    ),
    "frontend_framework": (
        "react", "vue", "angular", "svelte", "next.js", "tailwindcss", "bootstrap",
    ),
    "infra": (
        "docker", "kubernetes", "terraform", "ansible", "nginx", "apache",
    ),
    "cloud": (
        "aws", "azure", "netlify", "vercel", "cloudflare",
    ),
    "llm_provider": (
        "openai", "anthropic", "claude", "gpt-4", "gemini", "groq", "ollama",
        "openrouter", "mistral", "llama",
    ),
}

# Índice inverso: tecnología casefold → categoría
_TECH_TO_CATEGORY: dict[str, str] = {}
for _cat, _techs in _TECH_CATEGORIES.items():
    for _t in _techs:
        _TECH_TO_CATEGORY[_t] = _cat

# Todas las tecnologías como set para búsqueda rápida
_ALL_TECHNOLOGIES: frozenset[str] = frozenset(_TECH_TO_CATEGORY)

# Patrón de单词边界 para extraer tecnologías
_TECH_PATTERN = re.compile(
    r"(?<![\w.])(" + "|".join(re.escape(t) for t in sorted(_ALL_TECHNOLOGIES, key=len, reverse=True)) + r")(?![\w])",
    re.IGNORECASE,
)

log = get_logger("knowledge_store")


class KnowledgeStore:
    """CRUD del grafo. Toda escritura pasa por acá; nadie escribe SQL suelto
    contra `knowledge_nodes`/`knowledge_relations`."""

    def __init__(self, database_path: Path) -> None:
        self._database_path = database_path

    # --- nodos ---------------------------------------------------------

    def upsert_node(self, node: KnowledgeNode) -> KnowledgeNode:
        """Inserta o actualiza por `node_id`. No fusiona ni resuelve
        conflictos: para eso está `detect_conflict()` antes de llamar acá."""
        with connect(self._database_path) as conn:
            conn.execute(
                """
                INSERT INTO knowledge_nodes (
                    node_id, node_key, name, entity_type, kind, layer, content,
                    confidence, importance, provenance, metadata, embedding,
                    created_at, updated_at, last_verified
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(node_id) DO UPDATE SET
                    node_key=excluded.node_key,
                    name=excluded.name,
                    entity_type=excluded.entity_type,
                    kind=excluded.kind,
                    layer=excluded.layer,
                    content=excluded.content,
                    confidence=excluded.confidence,
                    importance=excluded.importance,
                    provenance=excluded.provenance,
                    metadata=excluded.metadata,
                    embedding=excluded.embedding,
                    updated_at=excluded.updated_at,
                    last_verified=excluded.last_verified
                """,
                self._row_for(node),
            )
            conn.commit()
        return node

    def get_node(self, node_id: str) -> KnowledgeNode | None:
        with connect(self._database_path) as conn:
            row = conn.execute(
                "SELECT * FROM knowledge_nodes WHERE node_id = ?", (node_id,)
            ).fetchone()
        return self._node_from_row(row) if row is not None else None

    def find_by_key(self, entity_type: EntityType, name: str) -> list[KnowledgeNode]:
        """Todos los nodos que hablan del mismo sujeto (`tipo:nombre`)."""
        key = f"{entity_type.value}:{name.strip().casefold()}"
        with connect(self._database_path) as conn:
            filas = conn.execute(
                "SELECT * FROM knowledge_nodes WHERE node_key = ? ORDER BY updated_at DESC",
                (key,),
            ).fetchall()
        return [self._node_from_row(f) for f in filas]

    def list_nodes(
        self,
        *,
        entity_type: EntityType | None = None,
        layer: MemoryLayer | None = None,
        limit: int = 200,
    ) -> list[KnowledgeNode]:
        clauses: list[str] = []
        params: list[object] = []
        if entity_type is not None:
            clauses.append("entity_type = ?")
            params.append(entity_type.value)
        if layer is not None:
            clauses.append("layer = ?")
            params.append(layer.value)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(limit)
        with connect(self._database_path) as conn:
            filas = conn.execute(
                f"SELECT * FROM knowledge_nodes {where} "
                f"ORDER BY importance DESC, updated_at DESC LIMIT ?",
                params,
            ).fetchall()
        return [self._node_from_row(f) for f in filas]

    def search_text(self, query: str, limit: int = 20) -> list[KnowledgeNode]:
        """Búsqueda por palabra clave sobre nombre y contenido.

        Deliberadamente simple (LIKE): es el carril *keyword* de un
        retrieval híbrido, no pretende ser la búsqueda semántica — esa la
        aporta `SemanticIndex` desde `MemoryEngine`."""
        patron = f"%{query.strip()}%"
        with connect(self._database_path) as conn:
            filas = conn.execute(
                "SELECT * FROM knowledge_nodes "
                "WHERE name LIKE ? COLLATE NOCASE OR content LIKE ? COLLATE NOCASE "
                "ORDER BY importance DESC, updated_at DESC LIMIT ?",
                (patron, patron, limit),
            ).fetchall()
        return [self._node_from_row(f) for f in filas]

    def nodes_with_embeddings(self, limit: int = 2000) -> list[KnowledgeNode]:
        """Nodos que ya tienen vector calculado.

        Existe para la similitud semántica de la galaxia: comparar contra
        todo el grafo traería nodos sin vector que después hay que descartar
        uno por uno."""
        with connect(self._database_path) as conn:
            filas = conn.execute(
                "SELECT * FROM knowledge_nodes WHERE embedding IS NOT NULL "
                "ORDER BY importance DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [self._node_from_row(f) for f in filas]

    def count_embedded_nodes(self) -> int:
        with connect(self._database_path) as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS c FROM knowledge_nodes WHERE embedding IS NOT NULL"
            ).fetchone()
        return int(row["c"])

    def count_nodes(self) -> int:
        with connect(self._database_path) as conn:
            row = conn.execute("SELECT COUNT(*) AS c FROM knowledge_nodes").fetchone()
        return int(row["c"])

    # --- conflictos (sección 24) ---------------------------------------

    def detect_conflict(self, incoming: KnowledgeNode) -> ConflictReport | None:
        """`ConflictReport` si ya existe un nodo del mismo sujeto con
        contenido distinto; `None` si es nuevo o dice lo mismo.

        Dos capas de comparación:

        1. **Exacta normalizada** — contenido normalizado por espacios y
           mayúsculas. Conservadora: prefiere un falso negativo antes que
           molestar al usuario con un conflicto inventado.
        2. **Semántica** — detecta tecnologías incompatibles dentro de la
           misma categoría (bases de datos, frameworks, lenguajes). Un
           nodo que dice "PostgreSQL" y otro que dice "MongoDB" son
           conflictos reales aunque la redacción sea completamente
           distinta."""
        existentes = self.find_by_key(incoming.entity_type, incoming.name)
        for existente in existentes:
            if existente.node_id == incoming.node_id:
                continue
            # Capa 1: igualdad exacta normalizada
            if self._normalizar(existente.content) != self._normalizar(incoming.content):
                # Capa 2: si ambos lados mencionan tecnologías, verificar
                # que no sean incompatibles. Si no hay tecnologías en ambos
                # lados, el conflicto se mantiene por diferencia textual.
                if self._has_semantic_conflict(existente.content, incoming.content):
                    return ConflictReport(existing=existente, incoming=incoming)
                terms_a = _extract_key_terms(existente.content)
                terms_b = _extract_key_terms(incoming.content)
                if not terms_a and not terms_b:
                    # Sin tecnologías en ningún lado: conflicto por diferencia
                    # textual (comportamiento original).
                    return ConflictReport(existing=existente, incoming=incoming)
        return None

    @staticmethod
    def _has_semantic_conflict(text_a: str, text_b: str) -> bool:
        """Verifica si dos textos contienen tecnologías incompatibles.

        Dos textos tienen conflicto semántico si mencionan tecnologías
        *distintas* dentro de la misma categoría (ej: PostgreSQL vs
        MongoDB en 'database'). Si ambas partes mencionan la misma
        tecnología, o si una no menciona nada, no hay conflicto."""
        terms_a = _extract_key_terms(text_a)
        terms_b = _extract_key_terms(text_b)
        if not terms_a or not terms_b:
            return False
        # Agrupar por categoría
        cats_a: dict[str, set[str]] = {}
        cats_b: dict[str, set[str]] = {}
        for t in terms_a:
            cat = _TECH_TO_CATEGORY.get(t)
            if cat:
                cats_a.setdefault(cat, set()).add(t)
        for t in terms_b:
            cat = _TECH_TO_CATEGORY.get(t)
            if cat:
                cats_b.setdefault(cat, set()).add(t)
        # Conflicto si alguna categoría tiene tecnologías distintas
        for cat in set(cats_a) & set(cats_b):
            if cats_a[cat] != cats_b[cat]:
                return True
        return False

    # --- relaciones ----------------------------------------------------

    def add_relation(self, relation: Relationship) -> Relationship:
        """Idempotente por `(source_id, target_id, type)`: afirmar dos veces
        que A usa B no crea dos aristas."""
        with connect(self._database_path) as conn:
            conn.execute(
                """
                INSERT INTO knowledge_relations (
                    relation_id, source_id, target_id, type, confidence,
                    provenance, metadata, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(source_id, target_id, type) DO UPDATE SET
                    confidence=excluded.confidence,
                    provenance=excluded.provenance,
                    metadata=excluded.metadata
                """,
                (
                    relation.relation_id,
                    relation.source_id,
                    relation.target_id,
                    relation.type.value,
                    relation.confidence,
                    json.dumps(relation.provenance.to_dict(), ensure_ascii=False),
                    json.dumps(relation.metadata, ensure_ascii=False),
                    relation.created_at.isoformat(),
                ),
            )
            conn.commit()
        return relation

    def relations_for(
        self, node_id: str, *, direction: str = "both", type: RelationType | None = None
    ) -> list[Relationship]:
        if direction not in {"out", "in", "both"}:
            raise ValueError("direction debe ser 'out', 'in' o 'both'.")
        if direction == "out":
            where, params = "source_id = ?", [node_id]
        elif direction == "in":
            where, params = "target_id = ?", [node_id]
        else:
            where, params = "(source_id = ? OR target_id = ?)", [node_id, node_id]
        if type is not None:
            where += " AND type = ?"
            params.append(type.value)
        with connect(self._database_path) as conn:
            filas = conn.execute(
                f"SELECT * FROM knowledge_relations WHERE {where} ORDER BY created_at", params
            ).fetchall()
        return [self._relation_from_row(f) for f in filas]

    def neighbors(self, node_id: str, *, depth: int = 1) -> list[KnowledgeNode]:
        """Nodos alcanzables desde `node_id` hasta `depth` saltos.

        BFS explícito en Python en vez de un CTE recursivo: el grafo de un
        Second Brain personal es chico, y esto se lee y se depura. El nodo
        de origen nunca se incluye en el resultado."""
        if depth < 1:
            raise ValueError("depth debe ser >= 1.")
        vistos: set[str] = {node_id}
        frontera: list[str] = [node_id]
        alcanzados: list[str] = []

        for _ in range(depth):
            siguiente: list[str] = []
            for actual in frontera:
                for rel in self.relations_for(actual):
                    otro = rel.target_id if rel.source_id == actual else rel.source_id
                    if otro not in vistos:
                        vistos.add(otro)
                        siguiente.append(otro)
                        alcanzados.append(otro)
            if not siguiente:
                break
            frontera = siguiente

        nodos = [self.get_node(nid) for nid in alcanzados]
        return [n for n in nodos if n is not None]

    def count_relations(self) -> int:
        with connect(self._database_path) as conn:
            row = conn.execute("SELECT COUNT(*) AS c FROM knowledge_relations").fetchone()
        return int(row["c"])

    # --- helpers -------------------------------------------------------

    @staticmethod
    def _normalizar(texto: str) -> str:
        return " ".join(texto.split()).casefold()

    @staticmethod
    def _row_for(node: KnowledgeNode) -> tuple:
        return (
            node.node_id,
            node.key,
            node.name,
            node.entity_type.value,
            node.kind.value,
            node.layer.value,
            node.content,
            node.confidence,
            node.importance,
            json.dumps(node.provenance.to_dict(), ensure_ascii=False),
            json.dumps(node.metadata, ensure_ascii=False),
            json.dumps(list(node.embedding)) if node.embedding is not None else None,
            node.created_at.isoformat(),
            node.updated_at.isoformat(),
            node.last_verified.isoformat() if node.last_verified else None,
        )

    @staticmethod
    def _node_from_row(row: sqlite3.Row) -> KnowledgeNode:
        return KnowledgeNode.from_dict(
            {
                "node_id": row["node_id"],
                "name": row["name"],
                "entity_type": row["entity_type"],
                "kind": row["kind"],
                "layer": row["layer"],
                "content": row["content"],
                "confidence": row["confidence"],
                "importance": row["importance"],
                "provenance": json.loads(row["provenance"]),
                "metadata": json.loads(row["metadata"]),
                "embedding": json.loads(row["embedding"]) if row["embedding"] else None,
                "created_at": row["created_at"],
                "updated_at": row["updated_at"],
                "last_verified": row["last_verified"],
            }
        )

    @staticmethod
    def _relation_from_row(row: sqlite3.Row) -> Relationship:
        return Relationship.from_dict(
            {
                "relation_id": row["relation_id"],
                "source_id": row["source_id"],
                "target_id": row["target_id"],
                "type": row["type"],
                "confidence": row["confidence"],
                "provenance": json.loads(row["provenance"]),
                "metadata": json.loads(row["metadata"]),
                "created_at": row["created_at"],
            }
        )


def nodes_by_id(nodes: Iterable[KnowledgeNode]) -> dict[str, KnowledgeNode]:
    return {n.node_id: n for n in nodes}


def _extract_key_terms(text: str) -> set[str]:
    """Extrae tecnologías conocidas de un texto.

    Devuelve un set de nombres casefolded. Un texto vacío o sin
    tecnologías devuelve un set vacío. No inventa: solo reconoce lo que
    está en el léxico."""
    if not text.strip():
        return set()
    return {match.group(1).casefold() for match in _TECH_PATTERN.finditer(text)}
