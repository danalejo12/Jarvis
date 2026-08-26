"""RAG: recuperación con evidencia y citas.

```
Consulta
   ↓ análisis de consulta
   ↓ carriles en paralelo: vector · palabra clave (fragmentos) · grafo · vault
   ↓ reranking (puntaje × confiabilidad de fuente × confianza)
   ↓ diversidad (ningún documento monopoliza la respuesta)
   ↓ selección de evidencia (presupuesto de caracteres)
   ↓ EvidenceSet citable
```

Dos decisiones que definen el comportamiento:

**Devolver cero evidencia es un resultado válido y frecuente.** Un
recuperador que siempre devuelve `top_k` resultados obliga al LLM a citar lo
menos malo que había, y eso se lee igual de convincente que una cita buena.
`EvidenceSet.is_empty` existe para que quien pregunta pueda decir "no sé".

**Cada evidencia sabe de dónde salió y por qué carril llegó.** Es lo que
hace que "¿de dónde sacaste eso?" tenga una respuesta verificable en vez de
una reconstrucción a posteriori.
"""

from __future__ import annotations

import re
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import StrEnum

from app.core.logging_setup import get_logger
from app.knowledge.documents import DocumentChunk, content_fingerprint
from app.knowledge.embeddings import EmbeddingProvider, EmbeddingsUnavailableError, NullEmbeddingProvider
from app.knowledge.schema import EntityType, KnowledgeNode, Provenance
from app.knowledge.store import KnowledgeStore
from app.knowledge.vectors import VectorStore

log = get_logger("rag")


class RetrievalLane(StrEnum):
    """Por qué carril llegó una evidencia."""

    VECTOR = "vector"
    KEYWORD_CHUNK = "keyword_chunk"
    GRAPH = "graph"
    GRAPH_NEIGHBOR = "graph_neighbor"
    VAULT = "vault"


#: Peso de cada carril en el reranking. El vector pesa más porque trae una
#: similitud real medida contra la consulta; los demás aportan un puntaje
#: fijo (encontraron o no encontraron la palabra) y no deberían competir de
#: igual a igual con una similitud calculada.
_LANE_WEIGHT: dict[RetrievalLane, float] = {
    RetrievalLane.VECTOR: 1.00,
    RetrievalLane.KEYWORD_CHUNK: 0.72,
    RetrievalLane.GRAPH: 0.68,
    RetrievalLane.VAULT: 0.60,
    RetrievalLane.GRAPH_NEIGHBOR: 0.35,
}

#: Tope de evidencias del mismo documento. Sin esto, un documento largo y muy
#: pertinente ocupa las cinco posiciones y la respuesta pierde toda otra
#: perspectiva — incluida la que la contradice.
MAX_PER_DOCUMENT = 3

#: Presupuesto de caracteres de evidencia que se le pasa al LLM. Más que esto
#: empuja el historial fuera de la ventana de contexto y empeora la respuesta
#: en vez de mejorarla.
DEFAULT_CHAR_BUDGET = 6000

_STOPWORDS = frozenset({
    "que", "cual", "cuales", "como", "donde", "cuando", "quien", "por", "para",
    "the", "what", "which", "how", "where", "when", "who", "why", "and", "for",
    "del", "las", "los", "una", "unos", "unas", "con", "sin", "sobre", "esto",
    "eso", "mi", "mis", "tu", "sus", "es", "son", "era", "fue", "hay", "tiene",
    "dime", "decime", "sabes", "sabés", "acerca", "algo", "mas", "más",
})

_WORD = re.compile(r"[\wáéíóúñÁÉÍÓÚÑ.#+-]{3,}")

#: Frases con las que el usuario pide la procedencia de lo último dicho.
_SOURCE_REQUEST = re.compile(
    r"(?:de d[oó]nde (?:lo )?(?:sacaste|saliste|sale|viene)|"
    r"cu[aá]l(?:es)? (?:es|son) (?:la|las) fuente|qu[eé] fuente|"
    r"c[oó]mo lo sab[eé]s|according to what|what source|where did you get)",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class QueryAnalysis:
    """Lectura mínima y honesta de la consulta.

    No pretende ser comprensión del lenguaje: extrae términos e indica si el
    usuario está pidiendo fuentes. Cualquier cosa más ambiciosa acá sería un
    clasificador improvisado compitiendo con el LLM que viene después."""

    text: str
    keywords: tuple[str, ...] = ()
    wants_sources: bool = False

    @classmethod
    def of(cls, query: str) -> QueryAnalysis:
        palabras = [w.lower() for w in _WORD.findall(query)]
        claves = tuple(dict.fromkeys(w for w in palabras if w not in _STOPWORDS))
        return cls(
            text=query.strip(),
            keywords=claves,
            wants_sources=bool(_SOURCE_REQUEST.search(query)),
        )


@dataclass(frozen=True)
class Evidence:
    """Un pedazo de conocimiento recuperado, con su procedencia."""

    text: str
    provenance: Provenance
    lane: RetrievalLane
    raw_score: float
    confidence: float
    section: str = ""
    document_id: str = ""
    node_id: str = ""

    @property
    def score(self) -> float:
        """Puntaje final: pertinencia × peso del carril × confiabilidad de la
        fuente × confianza declarada. Un match perfecto en una fuente dudosa
        no debe ganarle a uno bueno en una fuente sólida."""
        return (
            max(self.raw_score, 0.0)
            * _LANE_WEIGHT.get(self.lane, 0.5)
            * self.provenance.trust
            * max(self.confidence, 0.05)
        )

    @property
    def fingerprint(self) -> str:
        return content_fingerprint(self.text)

    def citation(self) -> str:
        base = self.provenance.label or self.provenance.locator
        ubicacion = f" › {self.section}" if self.section else ""
        return f"{base}{ubicacion} ({self.provenance.type.value}, confianza {self.confidence:.0%})"

    def preview(self, max_chars: int = 200) -> str:
        limpio = " ".join(self.text.split())
        return limpio if len(limpio) <= max_chars else f"{limpio[:max_chars].rstrip()}…"


@dataclass
class EvidenceSet:
    """Lo recuperado para una consulta, listo para citar."""

    query: str
    evidences: list[Evidence] = field(default_factory=list)
    lanes_used: tuple[RetrievalLane, ...] = ()
    vector_search_available: bool = False
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    @property
    def is_empty(self) -> bool:
        return not self.evidences

    @property
    def confidence(self) -> float:
        """Confianza global: la de la mejor evidencia, atenuada cuando hay una
        sola. Una única coincidencia es más frágil que tres que coinciden."""
        if not self.evidences:
            return 0.0
        mejor = max(e.confidence for e in self.evidences)
        return mejor if len(self.evidences) > 1 else mejor * 0.85

    def citations(self) -> list[str]:
        vistas: list[str] = []
        for evidencia in self.evidences:
            cita = evidencia.citation()
            if cita not in vistas:
                vistas.append(cita)
        return vistas

    def format_for_llm(self, char_budget: int = DEFAULT_CHAR_BUDGET) -> str:
        """Bloque de evidencia para el prompt.

        Cuando no hay nada, lo dice explícitamente en vez de devolver vacío:
        un bloque vacío deja al modelo respondiendo de memoria sin saber que
        la memoria del usuario no tenía nada — y sonando igual de seguro."""
        if not self.evidences:
            return (
                "No hay información en la memoria de JARVIS sobre esto. "
                "Respondé con tu conocimiento general y decí explícitamente "
                "que no proviene de la memoria del usuario."
            )

        lineas = ["Evidencia recuperada de la memoria de JARVIS:", ""]
        usados = 0
        for i, evidencia in enumerate(self.evidences, start=1):
            bloque = (
                f"[{i}] {evidencia.citation()}\n{' '.join(evidencia.text.split())}\n"
            )
            if usados + len(bloque) > char_budget:
                break
            lineas.append(bloque)
            usados += len(bloque)

        lineas.append(
            "Usá esta evidencia para responder y citá los números entre corchetes. "
            "Si la evidencia no alcanza para responder, decilo en vez de completar."
        )
        return "\n".join(lineas)

    def sources_block(self) -> str:
        """Respuesta a "¿de dónde sacaste eso?"."""
        if not self.evidences:
            return "No usé ninguna fuente de tu memoria para esa respuesta."
        lineas = [f"Consulta: «{self.query}»", ""]
        for i, evidencia in enumerate(self.evidences, start=1):
            lineas.append(f"{i}. {evidencia.citation()}")
            lineas.append(f"   «{evidencia.preview(180)}»")
            lineas.append(f"   vía {evidencia.lane.value} · pertinencia {evidencia.score:.2f}")
        lineas.append("")
        lineas.append(f"Confianza global: {self.confidence:.0%}")
        return "\n".join(lineas)


class Retriever:
    """Recuperación híbrida sobre fragmentos, grafo y vault."""

    def __init__(
        self,
        vector_store: VectorStore,
        knowledge_store: KnowledgeStore,
        *,
        embeddings: EmbeddingProvider | None = None,
        memory_engine=None,
    ) -> None:
        self._vectors = vector_store
        self._graph = knowledge_store
        self._embeddings = embeddings or NullEmbeddingProvider()
        self._memory = memory_engine

    @property
    def vector_search_available(self) -> bool:
        return self._embeddings.available and self._vectors.count_embedded() > 0

    def retrieve(
        self,
        query: str,
        *,
        top_k: int = 5,
        expand_graph: bool = False,
        min_vector_score: float = 0.25,
    ) -> EvidenceSet:
        """Recupera evidencia para la consulta.

        `min_vector_score` corta el ruido semántico: sin umbral, cualquier
        consulta trae los `top_k` fragmentos "menos lejanos" del corpus, y
        parecen pertinentes cuando no lo son."""
        analisis = QueryAnalysis.of(query)
        if not analisis.text:
            return EvidenceSet(query=query)

        candidatos: list[Evidence] = []
        carriles: list[RetrievalLane] = []

        vectoriales = self._lane_vector(analisis, top_k * 3, min_vector_score)
        if vectoriales:
            candidatos.extend(vectoriales)
            carriles.append(RetrievalLane.VECTOR)

        por_palabra = self._lane_keyword_chunks(analisis, top_k * 2)
        if por_palabra:
            candidatos.extend(por_palabra)
            carriles.append(RetrievalLane.KEYWORD_CHUNK)

        del_grafo = self._lane_graph(analisis, top_k * 2)
        if del_grafo:
            candidatos.extend(del_grafo)
            carriles.append(RetrievalLane.GRAPH)

        del_vault = self._lane_vault(analisis, top_k)
        if del_vault:
            candidatos.extend(del_vault)
            carriles.append(RetrievalLane.VAULT)

        if expand_graph:
            vecinos = self._lane_graph_neighbors(candidatos)
            if vecinos:
                candidatos.extend(vecinos)
                carriles.append(RetrievalLane.GRAPH_NEIGHBOR)

        seleccionadas = self._rerank(candidatos, top_k)
        return EvidenceSet(
            query=analisis.text,
            evidences=seleccionadas,
            lanes_used=tuple(carriles),
            vector_search_available=self.vector_search_available,
        )

    # --- carriles ------------------------------------------------------

    def _lane_vector(self, analisis: QueryAnalysis, limite: int, min_score: float) -> list[Evidence]:
        if not self._embeddings.available:
            return []
        try:
            vector = self._embeddings.embed_one(analisis.text)
        except EmbeddingsUnavailableError:
            return []
        except Exception as exc:  # noqa: BLE001 — una consulta no debe caerse por el modelo
            log.warning("[RAG] Fallo embebiendo la consulta: %s", exc)
            return []

        resultados = self._vectors.search_vector(vector, top_k=limite, min_score=min_score)
        return [self._from_chunk(chunk, RetrievalLane.VECTOR, score) for chunk, score in resultados]

    def _lane_keyword_chunks(self, analisis: QueryAnalysis, limite: int) -> list[Evidence]:
        evidencias: list[Evidence] = []
        # Se consultan los términos más informativos, no la frase entera: un
        # LIKE con la pregunta completa casi nunca coincide con nada.
        for termino in analisis.keywords[:4]:
            for chunk in self._vectors.search_text(termino, top_k=limite):
                evidencias.append(self._from_chunk(chunk, RetrievalLane.KEYWORD_CHUNK, 1.0))
        return evidencias

    def _lane_graph(self, analisis: QueryAnalysis, limite: int) -> list[Evidence]:
        evidencias: list[Evidence] = []
        for termino in analisis.keywords[:4]:
            for nodo in self._graph.search_text(termino, limit=limite):
                evidencias.append(self._from_node(nodo, RetrievalLane.GRAPH, 1.0))
        return evidencias

    def _lane_graph_neighbors(self, candidatos: list[Evidence]) -> list[Evidence]:
        vecinos: dict[str, KnowledgeNode] = {}
        for evidencia in candidatos:
            if not evidencia.node_id:
                continue
            for nodo in self._graph.neighbors(evidencia.node_id, depth=1):
                vecinos[nodo.node_id] = nodo
        return [self._from_node(n, RetrievalLane.GRAPH_NEIGHBOR, 1.0) for n in vecinos.values()]

    def _lane_vault(self, analisis: QueryAnalysis, limite: int) -> list[Evidence]:
        if self._memory is None:
            return []
        try:
            hits = self._memory.search(analisis.text, top_k=limite, use_semantic=False)
        except Exception as exc:  # noqa: BLE001
            log.warning("[RAG] Fallo consultando el vault: %s", exc)
            return []
        return [
            Evidence(
                text=hit.content,
                provenance=hit.provenance,
                lane=RetrievalLane.VAULT,
                raw_score=hit.score,
                confidence=hit.confidence,
                node_id=hit.node.node_id if hit.node is not None else "",
            )
            for hit in hits
            if hit.content.strip()
        ]

    # --- reranking -----------------------------------------------------

    def _rerank(self, candidatos: list[Evidence], top_k: int) -> list[Evidence]:
        """Deduplica, ordena y diversifica.

        La diversificación no es cosmética: sin ella, un documento largo y
        pertinente ocupa todas las posiciones y la respuesta pierde cualquier
        otra fuente, incluida la que lo contradice."""
        mejores: dict[str, Evidence] = {}
        for evidencia in candidatos:
            if not evidencia.text.strip():
                continue
            clave = evidencia.fingerprint
            actual = mejores.get(clave)
            if actual is None or evidencia.score > actual.score:
                mejores[clave] = evidencia

        ordenadas = sorted(mejores.values(), key=lambda e: e.score, reverse=True)

        seleccionadas: list[Evidence] = []
        por_documento: dict[str, int] = {}
        for evidencia in ordenadas:
            clave_doc = evidencia.document_id or evidencia.provenance.locator
            if por_documento.get(clave_doc, 0) >= MAX_PER_DOCUMENT:
                continue
            por_documento[clave_doc] = por_documento.get(clave_doc, 0) + 1
            seleccionadas.append(evidencia)
            if len(seleccionadas) >= top_k:
                break
        return seleccionadas

    # --- conversión ----------------------------------------------------

    @staticmethod
    def _from_chunk(chunk: DocumentChunk, lane: RetrievalLane, score: float) -> Evidence:
        return Evidence(
            text=chunk.text,
            provenance=chunk.provenance,
            lane=lane,
            raw_score=score,
            # La confianza de un fragmento es la de su fuente: un fragmento no
            # es "más cierto" que el documento del que salió.
            confidence=chunk.provenance.trust,
            section=chunk.section,
            document_id=chunk.document_id,
        )

    @staticmethod
    def _from_node(node: KnowledgeNode, lane: RetrievalLane, score: float) -> Evidence:
        return Evidence(
            text=node.content or node.name,
            provenance=node.provenance,
            lane=lane,
            raw_score=score,
            confidence=node.effective_confidence,
            # El nombre de la entidad, no su tipo: "arq.md › PostgreSQL" le
            # dice al usuario qué encontró; "arq.md › technology", nada.
            section=node.name,
            node_id=node.node_id,
        )


class CitationManager:
    """Recuerda qué evidencia sostuvo cada respuesta.

    Es lo que hace que "¿de dónde sacaste eso?" sea verificable: se devuelve
    la evidencia que **realmente** se usó, guardada en el momento, no una
    reconstrucción a posteriori (que sería otra respuesta generada, con el
    mismo riesgo de inventar que se está tratando de eliminar).

    El historial es acotado: es contexto de sesión, no un registro de
    auditoría — para eso ya está `audit_log`.
    """

    def __init__(self, max_history: int = 20) -> None:
        self._history: deque[EvidenceSet] = deque(maxlen=max_history)

    def record(self, evidence_set: EvidenceSet) -> None:
        self._history.append(evidence_set)

    @property
    def last(self) -> EvidenceSet | None:
        return self._history[-1] if self._history else None

    def history(self) -> list[EvidenceSet]:
        return list(self._history)

    def clear(self) -> None:
        self._history.clear()

    def explain_last(self) -> str:
        ultimo = self.last
        if ultimo is None:
            return "Todavía no consulté tu memoria en esta sesión, así que no hay fuentes que mostrar."
        return ultimo.sources_block()

    def find_for(self, query: str) -> EvidenceSet | None:
        """Busca hacia atrás el conjunto de una consulta concreta. Útil cuando
        el usuario pregunta por las fuentes de algo que no fue lo último."""
        objetivo = query.strip().casefold()
        for conjunto in reversed(self._history):
            if conjunto.query.casefold() == objetivo:
                return conjunto
        return None
