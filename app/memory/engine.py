"""`MemoryEngine`: una sola puerta a todo lo que JARVIS recuerda.

Antes de esta fase había **dos** búsquedas de memoria y ninguna las
coordinaba: `ObsidianVault.search_notes()` (substring, en producción) y
`SemanticIndex.search()` (embeddings, escrita pero nunca importada por
nadie). Duplicación exacta del mismo concepto — justo lo que la regla
fundamental del proyecto prohíbe.

`MemoryEngine` no reemplaza a ninguna de las dos: las **compone**. El vault
sigue siendo el dueño de las notas, el `KnowledgeStore` del grafo y
`SemanticIndex` de los embeddings. Lo que aporta es el retrieval híbrido con
procedencia, que es la pieza sobre la que se apoya el RAG de la Fase 2.

Diseño deliberado:

- **La búsqueda semántica es opcional y perezosa.** Cargar
  `sentence-transformers` cuesta cientos de MB y varios segundos; JARVIS
  tiene que arrancar sin eso. Si no está disponible, el motor degrada a
  keyword y **lo dice** (`semantic_available`), nunca finge.
- **Todo resultado trae su fuente.** No hay forma de obtener un `MemoryHit`
  sin `provenance`: eso es lo que hace posible responder "¿de dónde sacaste
  eso?" con la verdad.
- **Escribir puede fallar por conflicto.** `remember()` devuelve el nodo
  *y* el conflicto detectado; no pisa un recuerdo anterior en silencio.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import TYPE_CHECKING

from app.core.logging_setup import get_logger
from app.knowledge.schema import (
    ConflictReport,
    EntityType,
    KnowledgeNode,
    MemoryKind,
    MemoryLayer,
    Provenance,
    RelationType,
    Relationship,
    SourceType,
)
from app.knowledge.store import KnowledgeStore
from app.memory.vault import CATEGORIES, Note, ObsidianVault

if TYPE_CHECKING:
    from app.memory.semantic import SemanticIndex

log = get_logger("memory_engine")

#: Puntajes base de los carriles no semánticos. La búsqueda semántica trae
#: su propia similitud coseno real (0..1); estos son los pesos con los que
#: un match exacto de palabra clave compite contra ella. Un keyword del
#: grafo pesa un poco más que uno del vault porque el nodo del grafo tiene
#: confianza y procedencia declaradas, y la nota suelta no.
_SCORE_KEYWORD_VAULT = 0.55
_SCORE_KEYWORD_GRAPH = 0.65
_SCORE_GRAPH_NEIGHBOR = 0.35


class MemoryOrigin(StrEnum):
    """Por qué carril llegó un resultado. Se muestra al usuario: saber que
    algo salió de una vecindad del grafo y no de una coincidencia literal
    cambia cuánto conviene confiar en ello."""

    KEYWORD_VAULT = "keyword_vault"
    KEYWORD_GRAPH = "keyword_graph"
    SEMANTIC = "semantic"
    GRAPH_NEIGHBOR = "graph_neighbor"


@dataclass(frozen=True)
class MemoryHit:
    """Un resultado de memoria con su procedencia. Nunca se construye sin
    `provenance` — un recuerdo sin fuente no es citable."""

    title: str
    content: str
    score: float
    origin: MemoryOrigin
    provenance: Provenance
    node: KnowledgeNode | None = None
    note: Note | None = None

    @property
    def confidence(self) -> float:
        """Confianza efectiva: la del nodo si viene del grafo, la de la
        fuente si viene de una nota."""
        if self.node is not None:
            return self.node.effective_confidence
        return self.provenance.trust

    def cite(self) -> str:
        return (
            f"{self.title} — {self.provenance.describe()} · "
            f"confianza {self.confidence:.0%} · vía {self.origin.value}"
        )


@dataclass
class MemoryStats:
    notes: int
    nodes: int
    relations: int
    semantic_available: bool


class MemoryEngine:
    """Fachada de lectura/escritura de la memoria de JARVIS."""

    def __init__(
        self,
        vault: ObsidianVault,
        store: KnowledgeStore,
        semantic_index: "SemanticIndex | None" = None,
    ) -> None:
        self._vault = vault
        self._store = store
        self._semantic = semantic_index

    # --- estado --------------------------------------------------------

    @property
    def vault(self) -> ObsidianVault:
        return self._vault

    @property
    def store(self) -> KnowledgeStore:
        return self._store

    @property
    def semantic_available(self) -> bool:
        """`True` solo si hay un índice semántico cargado y utilizable.
        Se consulta antes de prometer búsqueda semántica a nadie."""
        return self._semantic is not None and bool(getattr(self._semantic, "available", False))

    def enable_semantic(self) -> bool:
        """Construye el índice semántico sobre las notas del vault.

        Costoso (descarga/carga el modelo de embeddings la primera vez), por
        eso es explícito y no ocurre en `__init__`. Devuelve si quedó
        realmente disponible — `False` si `sentence-transformers` no está
        instalado, sin lanzar: degradar a keyword es un modo de operación
        legítimo, no un error."""
        from app.memory.semantic import SemanticIndex

        indice = SemanticIndex()
        if not indice.available:
            log.info("[Memory] Índice semántico no disponible — sigo con búsqueda por palabra clave.")
            self._semantic = indice
            return False
        indice.build(self._all_notes())
        self._semantic = indice
        return True

    def stats(self) -> MemoryStats:
        return MemoryStats(
            notes=len(self._vault.list_notes()),
            nodes=self._store.count_nodes(),
            relations=self._store.count_relations(),
            semantic_available=self.semantic_available,
        )

    # --- lectura -------------------------------------------------------

    def search(
        self,
        query: str,
        top_k: int = 5,
        *,
        use_semantic: bool = True,
        expand_graph: bool = False,
    ) -> list[MemoryHit]:
        """Retrieval híbrido: palabra clave sobre el vault y sobre el grafo,
        más similitud semántica si está disponible.

        Los resultados se deduplican por título normalizado quedándose con
        el de mayor puntaje, y se ordenan por `score * confianza` — un match
        perfecto contra una fuente dudosa no debe ganarle a un match bueno
        contra una fuente sólida.

        `expand_graph` agrega los vecinos directos de los nodos encontrados
        (un salto). Sirve para "muéstrame todo lo relacionado con X" sin que
        el usuario tenga que saber los nombres exactos."""
        if not query.strip():
            return []

        hits: list[MemoryHit] = []
        hits.extend(self._search_vault(query))
        hits.extend(self._search_graph(query))
        if use_semantic and self.semantic_available:
            hits.extend(self._search_semantic(query, top_k))
        if expand_graph:
            hits.extend(self._expand_neighbors(hits))

        return self._rank(hits)[:top_k]

    def sources_for(self, query: str, top_k: int = 5) -> list[str]:
        """Las citas de lo que se usaría para responder `query`. Es la
        implementación real detrás de "¿de dónde sacaste eso?"."""
        return [hit.cite() for hit in self.search(query, top_k)]

    def related(self, name: str, entity_type: EntityType, depth: int = 1) -> list[KnowledgeNode]:
        """Vecindad de un sujeto del grafo. Vacío si el sujeto no existe."""
        nodos = self._store.find_by_key(entity_type, name)
        if not nodos:
            return []
        vecinos: dict[str, KnowledgeNode] = {}
        for nodo in nodos:
            for vecino in self._store.neighbors(nodo.node_id, depth=depth):
                vecinos[vecino.node_id] = vecino
        return list(vecinos.values())

    # --- escritura -----------------------------------------------------

    def remember(
        self,
        name: str,
        content: str,
        *,
        entity_type: EntityType = EntityType.CONCEPT,
        kind: MemoryKind = MemoryKind.FACT,
        layer: MemoryLayer = MemoryLayer.SEMANTIC,
        source: SourceType = SourceType.USER,
        locator: str = "conversación",
        confidence: float = 0.9,
        importance: float = 0.5,
    ) -> tuple[KnowledgeNode, ConflictReport | None]:
        """Guarda un recuerdo en el grafo.

        Devuelve `(nodo, conflicto)`. Si `conflicto` no es `None`, ya existía
        algo distinto sobre el mismo sujeto: **el nodo nuevo igual se guarda**
        (perder información que el usuario acaba de dar sería peor), pero el
        llamador tiene la obligación de mostrar el conflicto y pedir cuál es
        el autoritativo, en vez de decidirlo solo."""
        provenance = Provenance(type=source, locator=locator)
        nodo = KnowledgeNode(
            name=name,
            entity_type=entity_type,
            provenance=provenance,
            content=content,
            kind=kind,
            layer=layer,
            confidence=confidence,
            importance=importance,
        )
        conflicto = self._store.detect_conflict(nodo)
        self._store.upsert_node(nodo)
        if conflicto is not None:
            log.info("[Memory] Conflicto sobre '%s' — se requiere decisión del usuario.", name)
        return nodo, conflicto

    def link(
        self,
        source_node: KnowledgeNode,
        target_node: KnowledgeNode,
        relation: RelationType,
        *,
        source: SourceType = SourceType.INFERENCE,
        locator: str = "memory_engine",
        confidence: float = 0.7,
    ) -> Relationship:
        rel = Relationship(
            source_id=source_node.node_id,
            target_id=target_node.node_id,
            type=relation,
            provenance=Provenance(type=source, locator=locator),
            confidence=confidence,
        )
        return self._store.add_relation(rel)

    # --- carriles internos ---------------------------------------------

    def _search_vault(self, query: str) -> list[MemoryHit]:
        hits: list[MemoryHit] = []
        for nota in self._vault.search_notes(query):
            hits.append(
                MemoryHit(
                    title=f"{nota.category}/{nota.title}",
                    content=nota.content,
                    score=_SCORE_KEYWORD_VAULT,
                    origin=MemoryOrigin.KEYWORD_VAULT,
                    provenance=Provenance(
                        type=SourceType.VAULT_NOTE,
                        locator=f"{nota.category}/{nota.title}",
                        label=nota.title,
                    ),
                    note=nota,
                )
            )
        return hits

    def _search_graph(self, query: str) -> list[MemoryHit]:
        return [
            MemoryHit(
                title=nodo.name,
                content=nodo.content,
                score=_SCORE_KEYWORD_GRAPH,
                origin=MemoryOrigin.KEYWORD_GRAPH,
                provenance=nodo.provenance,
                node=nodo,
            )
            for nodo in self._store.search_text(query)
        ]

    def _search_semantic(self, query: str, top_k: int) -> list[MemoryHit]:
        assert self._semantic is not None  # garantizado por semantic_available
        resultados = self._semantic.search(query, top_k=top_k)
        return [
            MemoryHit(
                title=f"{r.note.category}/{r.note.title}",
                content=r.note.content,
                score=float(r.score),
                origin=MemoryOrigin.SEMANTIC,
                provenance=Provenance(
                    type=SourceType.VAULT_NOTE,
                    locator=f"{r.note.category}/{r.note.title}",
                    label=r.note.title,
                ),
                note=r.note,
            )
            for r in resultados
        ]

    def _expand_neighbors(self, hits: list[MemoryHit]) -> list[MemoryHit]:
        vecinos: dict[str, KnowledgeNode] = {}
        for hit in hits:
            if hit.node is None:
                continue
            for vecino in self._store.neighbors(hit.node.node_id, depth=1):
                vecinos[vecino.node_id] = vecino
        return [
            MemoryHit(
                title=nodo.name,
                content=nodo.content,
                score=_SCORE_GRAPH_NEIGHBOR,
                origin=MemoryOrigin.GRAPH_NEIGHBOR,
                provenance=nodo.provenance,
                node=nodo,
            )
            for nodo in vecinos.values()
        ]

    @staticmethod
    def _rank(hits: list[MemoryHit]) -> list[MemoryHit]:
        mejores: dict[str, MemoryHit] = {}
        for hit in hits:
            clave = hit.title.strip().casefold()
            actual = mejores.get(clave)
            if actual is None or hit.score > actual.score:
                mejores[clave] = hit
        return sorted(
            mejores.values(),
            key=lambda h: (h.score * max(h.confidence, 0.01), h.score),
            reverse=True,
        )

    def _all_notes(self) -> list[Note]:
        notas: list[Note] = []
        for categoria in CATEGORIES:
            for nombre in self._vault.list_notes(categoria):
                _, titulo = nombre.split("/", 1)
                nota = self._vault.read_note(categoria, titulo)
                if nota is not None:
                    notas.append(nota)
        return notas
