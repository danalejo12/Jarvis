"""Knowledge Galaxy: el grafo preparado para verse.

Esta capa **no dibuja nada**. Convierte el grafo que ya existe en un
`GalaxySnapshot`: un payload plano, serializable a JSON, con exactamente lo
que la vista necesita para renderizar y para que el usuario pueda preguntar
"¿de dónde salió esto?" sobre cualquier nodo.

Por qué el layout 3D **no** se calcula acá: las posiciones son estado de la
interacción, no del conocimiento. El usuario rota, hace foco, filtra y
vuelve — recalcular en el backend en cada gesto obligaría a un viaje
Python↔JS por frame. El backend manda *qué* hay y *cómo se conecta*; la
vista decide dónde poner cada cosa.

Dos propiedades que sostienen la honestidad de la visualización:

- **Los clusters son reales.** Se calculan como componentes conexas del
  subgrafo filtrado, con union-find. No son un agrupamiento estético ni una
  similitud inventada: dos nodos comparten color porque hay un camino real
  entre ellos.
- **Truncar se declara.** Un grafo grande se recorta a los nodos más
  relevantes, y el snapshot dice que se recortó y cuántos quedaron fuera.
  Una galaxia que muestra 300 de 5000 nodos sin avisar le hace creer al
  usuario que eso es todo lo que sabe.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable

from app.core.logging_setup import get_logger
from app.knowledge.schema import EntityType, KnowledgeNode, RelationType, Relationship
from app.knowledge.store import KnowledgeStore

log = get_logger("galaxy")

#: Tope de nodos por snapshot. Por encima de esto la simulación de fuerzas
#: en el canvas deja de ir a 60fps y, sobre todo, la vista deja de ser
#: legible: una nube de 2000 puntos no comunica nada.
DEFAULT_MAX_NODES = 300

#: Cuántos nodos se leen del store antes de rankear y recortar. Más amplio
#: que `DEFAULT_MAX_NODES` para que el recorte elija entre candidatos reales
#: y no entre los primeros que devolvió SQLite.
_CANDIDATE_POOL = 2000


@dataclass(frozen=True)
class GalaxyNode:
    """Un nodo listo para dibujar."""

    id: str
    label: str
    type: str
    kind: str
    confidence: float
    importance: float
    degree: int
    cluster: int
    source: str
    source_type: str
    updated_at: str
    summary: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "label": self.label,
            "type": self.type,
            "kind": self.kind,
            "confidence": round(self.confidence, 3),
            "importance": round(self.importance, 3),
            "degree": self.degree,
            "cluster": self.cluster,
            "source": self.source,
            "sourceType": self.source_type,
            "updatedAt": self.updated_at,
            "summary": self.summary,
        }


@dataclass(frozen=True)
class GalaxyEdge:
    source: str
    target: str
    type: str
    confidence: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "target": self.target,
            "type": self.type,
            "confidence": round(self.confidence, 3),
        }


@dataclass
class GalaxySnapshot:
    """Lo que la vista recibe. Todo número es real y calculado."""

    nodes: list[GalaxyNode] = field(default_factory=list)
    edges: list[GalaxyEdge] = field(default_factory=list)
    total_nodes: int = 0
    total_edges: int = 0
    truncated: bool = False
    clusters: int = 0
    filters: dict[str, Any] = field(default_factory=dict)
    available_types: list[str] = field(default_factory=list)

    @property
    def is_empty(self) -> bool:
        return not self.nodes

    def to_dict(self) -> dict[str, Any]:
        return {
            "nodes": [n.to_dict() for n in self.nodes],
            "edges": [e.to_dict() for e in self.edges],
            "stats": {
                "shown": len(self.nodes),
                "totalNodes": self.total_nodes,
                "totalEdges": self.total_edges,
                "shownEdges": len(self.edges),
                "clusters": self.clusters,
                "truncated": self.truncated,
                "hidden": max(0, self.total_nodes - len(self.nodes)),
            },
            "filters": self.filters,
            "availableTypes": self.available_types,
            "empty": self.is_empty,
        }


class _UnionFind:
    """Union-find con compresión de caminos. Componentes conexas en tiempo
    casi lineal, sin traer una librería de grafos para veinte líneas."""

    def __init__(self, keys: Iterable[str]) -> None:
        self._parent = {k: k for k in keys}

    def find(self, key: str) -> str:
        raiz = key
        while self._parent[raiz] != raiz:
            raiz = self._parent[raiz]
        while self._parent[key] != raiz:
            self._parent[key], key = raiz, self._parent[key]
        return raiz

    def union(self, a: str, b: str) -> None:
        raiz_a, raiz_b = self.find(a), self.find(b)
        if raiz_a != raiz_b:
            self._parent[raiz_b] = raiz_a

    def groups(self) -> dict[str, int]:
        """Índice de cluster por nodo, numerado de forma estable (por tamaño
        de componente y luego por nombre) para que dos snapshots iguales den
        los mismos colores."""
        por_raiz: dict[str, list[str]] = {}
        for clave in self._parent:
            por_raiz.setdefault(self.find(clave), []).append(clave)
        ordenadas = sorted(por_raiz.values(), key=lambda g: (-len(g), min(g)))
        return {clave: indice for indice, grupo in enumerate(ordenadas) for clave in grupo}


class GalaxyBuilder:
    """Arma snapshots del grafo para la vista."""

    def __init__(self, store: KnowledgeStore) -> None:
        self._store = store

    # --- snapshot ------------------------------------------------------

    def build(
        self,
        *,
        entity_types: list[str] | None = None,
        query: str = "",
        focus_id: str = "",
        depth: int = 2,
        min_confidence: float = 0.0,
        max_nodes: int = DEFAULT_MAX_NODES,
    ) -> GalaxySnapshot:
        """Construye la vista del grafo.

        Modos, en orden de precedencia:

        - **Foco** (`focus_id`): solo la vecindad de un nodo hasta `depth`
          saltos. Es el "mostrame todo lo relacionado con X".
        - **Búsqueda** (`query`): los nodos que coinciden y su vecindad
          inmediata — sin los vecinos, un resultado de búsqueda aparece como
          un punto suelto sin contexto.
        - **Panorama**: todo el grafo, filtrado y recortado.
        """
        tipos = self._normalize_types(entity_types)

        if focus_id:
            candidatos = self._focus_nodes(focus_id, depth)
        elif query.strip():
            candidatos = self._query_nodes(query, depth=1)
        else:
            candidatos = self._store.list_nodes(limit=_CANDIDATE_POOL)

        total_nodes = self._store.count_nodes()
        total_edges = self._store.count_relations()

        filtrados = [
            n
            for n in candidatos
            if (not tipos or n.entity_type.value in tipos)
            and n.effective_confidence >= min_confidence
        ]

        aristas = self._edges_between({n.node_id for n in filtrados})
        grados = self._degrees(aristas)

        # El recorte prioriza importancia y conectividad: un nodo con muchas
        # relaciones explica más de la galaxia que uno aislado, aunque el
        # aislado sea "importante" en abstracto.
        seleccionados = sorted(
            filtrados,
            key=lambda n: (n.importance * 2 + grados.get(n.node_id, 0) * 0.1, n.effective_confidence),
            reverse=True,
        )
        truncado = len(seleccionados) > max_nodes
        if truncado:
            seleccionados = seleccionados[:max_nodes]
            log.info(
                "[Galaxy] Grafo recortado a %d de %d nodos candidatos.", max_nodes, len(filtrados)
            )

        ids_visibles = {n.node_id for n in seleccionados}
        aristas_visibles = [
            a for a in aristas if a.source_id in ids_visibles and a.target_id in ids_visibles
        ]
        grados_visibles = self._degrees(aristas_visibles)
        clusters = self._clusters(ids_visibles, aristas_visibles)

        return GalaxySnapshot(
            nodes=[
                self._to_galaxy_node(n, grados_visibles.get(n.node_id, 0), clusters.get(n.node_id, 0))
                for n in seleccionados
            ],
            edges=[
                GalaxyEdge(
                    source=a.source_id,
                    target=a.target_id,
                    type=a.type.value,
                    confidence=a.effective_confidence,
                )
                for a in aristas_visibles
            ],
            total_nodes=total_nodes,
            total_edges=total_edges,
            truncated=truncado,
            clusters=len(set(clusters.values())) if clusters else 0,
            filters={
                "types": sorted(tipos),
                "query": query.strip(),
                "focusId": focus_id,
                "depth": depth,
                "minConfidence": min_confidence,
                "maxNodes": max_nodes,
            },
            available_types=self.available_types(),
        )

    def available_types(self) -> list[str]:
        """Tipos que **realmente** tienen nodos.

        Ofrecer los 16 tipos del esquema como filtros cuando 13 están vacíos
        hace que el usuario los pruebe y no pase nada."""
        presentes = {
            n.entity_type.value for n in self._store.list_nodes(limit=_CANDIDATE_POOL)
        }
        return [t.value for t in EntityType if t.value in presentes]

    # --- detalle de nodo -----------------------------------------------

    def node_detail(self, node_id: str) -> dict[str, Any] | None:
        """Panel de inspección de un nodo, con todo lo que pide la spec:
        nombre, tipo, descripción, entidades relacionadas, fuentes,
        confianza, última actualización y documentos que lo mencionan."""
        nodo = self._store.get_node(node_id)
        if nodo is None:
            return None

        relaciones = self._store.relations_for(node_id)
        salientes: list[dict[str, Any]] = []
        entrantes: list[dict[str, Any]] = []
        documentos: list[dict[str, Any]] = []

        for relacion in relaciones:
            es_saliente = relacion.source_id == node_id
            otro = self._store.get_node(relacion.target_id if es_saliente else relacion.source_id)
            if otro is None:
                continue
            entrada = {
                "id": otro.node_id,
                "label": otro.name,
                "type": otro.entity_type.value,
                "relation": relacion.type.value,
                "confidence": round(relacion.effective_confidence, 3),
            }
            # Un documento que MENCIONA el nodo es su procedencia, no una
            # relación conceptual: se muestra aparte, en "de dónde salió".
            if otro.entity_type is EntityType.DOCUMENT and relacion.type is RelationType.MENTIONS:
                documentos.append(entrada)
            elif es_saliente:
                salientes.append(entrada)
            else:
                entrantes.append(entrada)

        return {
            "id": nodo.node_id,
            "label": nodo.name,
            "type": nodo.entity_type.value,
            "kind": nodo.kind.value,
            "summary": nodo.content,
            "confidence": round(nodo.effective_confidence, 3),
            "declaredConfidence": round(nodo.confidence, 3),
            "importance": round(nodo.importance, 3),
            "source": nodo.provenance.describe(),
            "sourceType": nodo.provenance.type.value,
            "sourceLocator": nodo.provenance.locator,
            "excerpt": nodo.provenance.excerpt,
            "createdAt": nodo.created_at.isoformat(),
            "updatedAt": nodo.updated_at.isoformat(),
            "lastVerified": nodo.last_verified.isoformat() if nodo.last_verified else None,
            "stale": nodo.is_stale(max_age_days=90),
            "outgoing": salientes,
            "incoming": entrantes,
            "documents": documentos,
            "citation": nodo.cite(),
        }

    # --- búsqueda ------------------------------------------------------

    def search(self, query: str, limit: int = 12) -> list[dict[str, Any]]:
        """Resultados para el buscador de la galaxia.

        `KnowledgeStore.search_text` busca en nombre **y** contenido, lo
        cual es correcto para el RAG pero desconcertante en un buscador: al
        escribir "SQL" aparecen nodos cuyo nombre no lo contiene, solo
        porque el fragmento que los justifica lo menciona. Acá se reordena
        para que los que coinciden por nombre vayan primero, y dentro de
        cada grupo mande la confianza.

        Lista vacía si no hay coincidencias — nunca "lo más parecido" sin
        decirlo."""
        termino = query.strip()
        if not termino:
            return []

        encontrados = self._store.search_text(termino, limit=max(limit * 3, limit))
        objetivo = termino.casefold()
        ordenados = sorted(
            encontrados,
            key=lambda n: (objetivo not in n.name.casefold(), -n.effective_confidence, n.name),
        )
        return [
            {
                "id": n.node_id,
                "label": n.name,
                "type": n.entity_type.value,
                "confidence": round(n.effective_confidence, 3),
                "matchesName": objetivo in n.name.casefold(),
            }
            for n in ordenados[:limit]
        ]

    # --- internos ------------------------------------------------------

    @staticmethod
    def _normalize_types(entity_types: list[str] | None) -> set[str]:
        """Descarta tipos inexistentes en vez de fallar: la vista puede
        mandar un filtro viejo tras un cambio de esquema, y eso no debería
        romper la galaxia entera."""
        if not entity_types:
            return set()
        validos = {t.value for t in EntityType}
        return {t for t in entity_types if t in validos}

    def _focus_nodes(self, focus_id: str, depth: int) -> list[KnowledgeNode]:
        centro = self._store.get_node(focus_id)
        if centro is None:
            return []
        vecinos = self._store.neighbors(focus_id, depth=max(1, min(depth, 3)))
        return [centro, *vecinos]

    def _query_nodes(self, query: str, depth: int) -> list[KnowledgeNode]:
        coincidencias = self._store.search_text(query, limit=60)
        if not coincidencias:
            return []
        por_id = {n.node_id: n for n in coincidencias}
        # La vecindad inmediata da contexto: sin ella un resultado aparece
        # como un punto suelto y la galaxia no explica nada.
        for nodo in coincidencias:
            for vecino in self._store.neighbors(nodo.node_id, depth=depth):
                por_id.setdefault(vecino.node_id, vecino)
        return list(por_id.values())

    def _edges_between(self, node_ids: set[str]) -> list[Relationship]:
        vistas: set[str] = set()
        aristas: list[Relationship] = []
        for node_id in node_ids:
            for relacion in self._store.relations_for(node_id):
                if relacion.relation_id in vistas:
                    continue
                if relacion.source_id in node_ids and relacion.target_id in node_ids:
                    vistas.add(relacion.relation_id)
                    aristas.append(relacion)
        return aristas

    @staticmethod
    def _degrees(edges: list[Relationship]) -> dict[str, int]:
        grados: dict[str, int] = {}
        for arista in edges:
            grados[arista.source_id] = grados.get(arista.source_id, 0) + 1
            grados[arista.target_id] = grados.get(arista.target_id, 0) + 1
        return grados

    @staticmethod
    def _clusters(node_ids: set[str], edges: list[Relationship]) -> dict[str, int]:
        if not node_ids:
            return {}
        uf = _UnionFind(node_ids)
        for arista in edges:
            uf.union(arista.source_id, arista.target_id)
        return uf.groups()

    @staticmethod
    def _to_galaxy_node(node: KnowledgeNode, degree: int, cluster: int) -> GalaxyNode:
        resumen = " ".join(node.content.split())
        return GalaxyNode(
            id=node.node_id,
            label=node.name,
            type=node.entity_type.value,
            kind=node.kind.value,
            confidence=node.effective_confidence,
            importance=node.importance,
            degree=degree,
            cluster=cluster,
            source=node.provenance.describe(),
            source_type=node.provenance.type.value,
            updated_at=node.updated_at.isoformat(),
            summary=resumen[:200],
        )
