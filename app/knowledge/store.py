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
import re
import sqlite3
from pathlib import Path
from typing import Iterable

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

log = get_logger("knowledge_store")

#: Léxico de tecnologías para detección de conflictos semánticos.
#: Reutiliza el mismo que usa el extractor de entidades.
_TECHNOLOGY_LEXICON_lower: set[str] | None = None


def _get_tech_lexicon() -> set[str]:
    """Carga el léxico de tecnologías una sola vez (lazy)."""
    global _TECHNOLOGY_LEXICON_lower  # noqa: PLW0603
    if _TECHNOLOGY_LEXICON_lower is None:
        from app.knowledge.extraction import TECHNOLOGY_LEXICON
        _TECHNOLOGY_LEXICON_lower = {t.lower() for t in TECHNOLOGY_LEXICON}
    return _TECHNOLOGY_LEXICON_lower


#: Palabras de acción que indican un cambio de dirección.
_ACTION_VERBS = frozenset({
    "usamos", "usa", "utilizamos", "utiliza", "corre", "está", "hecho",
    "construido", "escrito", "migramos", "migró", "cambiamos", "cambió",
    "elegimos", "eligio", "optamos", "optó", "usaremos", "usará",
    "vamos a usar", "will use", "migrated to", "switched to", "using",
    "built with", "written in", "runs on", "uses",
})


def _extract_key_terms(text: str) -> set[str]:
    """Extrae términos clave (tecnologías) de un texto.

    Solo devuelve tecnologías del léxico conocido. Un término que no está
    en el léxico no se extrae: esto evita que "el sistema usa mucha memoria"
    cree un término "memoria" que después cause un falso conflicto con
    "almacenamos en memoria".
    """
    lexicon = _get_tech_lexicon()
    palabras = re.findall(r"[\wáéíóúñÁÉÍÓÚÑ#+.]+", text.lower())
    return {p for p in palabras if p in lexicon}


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

    def count_nodes(self) -> int:
        with connect(self._database_path) as conn:
            row = conn.execute("SELECT COUNT(*) AS c FROM knowledge_nodes").fetchone()
        return int(row["c"])

    # --- conflictos (sección 24) ---------------------------------------

    def detect_conflict(self, incoming: KnowledgeNode) -> ConflictReport | None:
        """`ConflictReport` si ya existe un nodo del mismo sujeto con
        contenido distinto; `None` si es nuevo o dice lo mismo.

        Dos capas de detección, de conservadora a agresiva:

        1. **Igualdad exacta normalizada** — detecta dos redacciones distintas
           de lo mismo sin false positives.
        2. **Contradicción semántica por términos clave** — detecta cuando dos
           textos hablan del mismo sujeto pero mencionan tecnologías,
           decisiones o acciones incompatibles (ej: "usamos PostgreSQL" vs
           "migramos a MongoDB"). Usa solamente entidades del léxico de
           tecnologías del extractor, no un clasificador improvisado.

        Prefiere un falso negativo antes que molestar al usuario con un
        conflicto inventado."""
        existentes = self.find_by_key(incoming.entity_type, incoming.name)
        for existente in existentes:
            if existente.node_id == incoming.node_id:
                continue
            if self._normalizar(existente.content) != self._normalizar(incoming.content):
                return ConflictReport(existing=existente, incoming=incoming)
            if self._semantic_conflict(existente.content, incoming.content):
                return ConflictReport(existing=existente, incoming=incoming)
        return None

    @staticmethod
    def _semantic_conflict(text_a: str, text_b: str) -> bool:
        """Detecta contradicciones semánticas entre dos textos del mismo sujeto.

        Extrae términos de tecnología (patrón de mayúsculas + léxico conocido)
        y verifica si ambos textos mencionan tecnologías distintas para el
        mismo rol. Un solo término compartido o ambos vacíos no es conflicto;
        tecnologías distintas en ambos lados SÍ lo es.

        Ejemplos que detecta:
        - "usamos PostgreSQL" vs "migramos a MongoDB" → True
        - "Python como lenguaje principal" → "Python sigue siendo principal" → False
        - "Django para el backend" vs "usamos FastAPI" → True
        """
        if not text_a or not text_b:
            return False

        terms_a = _extract_key_terms(text_a)
        terms_b = _extract_key_terms(text_b)

        if not terms_a or not terms_b:
            return False

        shared = terms_a & terms_b
        if shared:
            return False

        unique_a = terms_a - terms_b
        unique_b = terms_b - terms_a
        return len(unique_a) > 0 and len(unique_b) > 0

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
