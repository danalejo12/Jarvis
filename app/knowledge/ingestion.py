"""Pipeline de ingestión.

```
Documento → Parser → Chunker → Metadata → Embedding → Vector store
                                   ↓
                        Extracción de entidades
                                   ↓
                        Extracción de relaciones
                                   ↓
                          Knowledge Graph
```

Tres propiedades que el pipeline garantiza, y que son la diferencia entre
una ingestión usable y una que hay que rehacer cada vez:

1. **Idempotencia.** Reingerir un archivo que no cambió no hace nada:
   se compara la huella SHA-256 del contenido, no la fecha de modificación
   (que miente cada vez que un editor toca el archivo sin cambiarlo).
2. **Un archivo que falla no cancela el lote.** Ingerir una carpeta de 200
   archivos donde el número 43 es un PDF escaneado tiene que terminar con
   199 ingeridos y un error reportado, no con una excepción a mitad.
3. **Nada se inventa.** Sin proveedor de embeddings, los fragmentos se
   guardan igual pero **sin vector** — quedan recuperables por palabra clave
   y el sistema informa cuántos quedaron sin embeber. Nunca un vector de
   relleno.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.core.logging_setup import get_logger
from app.knowledge.chunking import Chunker
from app.knowledge.documents import DocumentChunk, SourceDocument
from app.knowledge.embeddings import EmbeddingProvider, EmbeddingsUnavailableError, NullEmbeddingProvider
from app.knowledge.extraction import EntityExtractor, ExtractionResult, RuleBasedExtractor
from app.knowledge.parsers import ParserError, ParserRegistry
from app.knowledge.schema import (
    EntityType,
    KnowledgeNode,
    MemoryKind,
    MemoryLayer,
    Provenance,
    RelationType,
    Relationship,
)
from app.knowledge.store import KnowledgeStore
from app.knowledge.vectors import VectorStore

log = get_logger("ingestion")

#: Carpetas que nunca se ingieren al recorrer un directorio. Indexar
#: `.venv/` o `node_modules/` no aporta conocimiento del usuario y multiplica
#: por cien el tiempo y el tamaño del índice.
SKIPPED_DIRECTORIES = frozenset({
    ".git", ".venv", "venv", "env", "__pycache__", "node_modules", ".pytest_cache",
    "dist", "build", ".mypy_cache", ".ruff_cache", ".idea", ".vscode", "site-packages",
    ".tox", "target", "bin", "obj",
})

#: Cuánto del documento se guarda como contenido de su nodo en el grafo.
_DOCUMENT_SUMMARY_CHARS = 400

#: Correspondencia entre tipo de entidad y tipo de recuerdo.
_KIND_BY_ENTITY: dict[EntityType, MemoryKind] = {
    EntityType.PERSON: MemoryKind.PERSON,
    EntityType.PROJECT: MemoryKind.PROJECT,
    EntityType.DECISION: MemoryKind.DECISION,
    EntityType.TASK: MemoryKind.TASK,
    EntityType.DOCUMENT: MemoryKind.DOCUMENT,
    EntityType.CONVERSATION: MemoryKind.CONVERSATION,
    EntityType.FUNCTION: MemoryKind.CODE_ENTITY,
    EntityType.CLASS: MemoryKind.CODE_ENTITY,
    EntityType.FILE: MemoryKind.CODE_ENTITY,
    EntityType.REPOSITORY: MemoryKind.CODE_ENTITY,
    EntityType.SOURCE: MemoryKind.SOURCE,
}


@dataclass
class IngestionResult:
    """Qué pasó realmente con un archivo. Todos los números son reales:
    ninguno se estima ni se asume."""

    locator: str
    title: str = ""
    document_id: str = ""
    chunks: int = 0
    embedded: int = 0
    entities: int = 0
    relations: int = 0
    skipped: bool = False
    reason: str = ""
    error: str = ""

    @property
    def ok(self) -> bool:
        return not self.error

    def summary(self) -> str:
        if self.error:
            return f"✗ {Path(self.locator).name}: {self.error}"
        if self.skipped:
            return f"= {Path(self.locator).name}: {self.reason}"
        sin_vector = self.chunks - self.embedded
        detalle = f"{self.chunks} fragmentos"
        if self.embedded:
            detalle += f" ({self.embedded} con vector)"
        elif sin_vector:
            detalle += " (sin vectores: búsqueda por palabra clave)"
        return f"✓ {self.title}: {detalle}, {self.entities} entidades, {self.relations} relaciones"


@dataclass
class IngestionReport:
    """Resultado de ingerir un lote."""

    results: list[IngestionResult] = field(default_factory=list)

    @property
    def ingested(self) -> list[IngestionResult]:
        return [r for r in self.results if r.ok and not r.skipped]

    @property
    def skipped(self) -> list[IngestionResult]:
        return [r for r in self.results if r.skipped]

    @property
    def failed(self) -> list[IngestionResult]:
        return [r for r in self.results if r.error]

    @property
    def total_chunks(self) -> int:
        return sum(r.chunks for r in self.results)

    @property
    def total_embedded(self) -> int:
        return sum(r.embedded for r in self.results)

    def summary(self) -> str:
        lineas = [
            f"Ingeridos: {len(self.ingested)} · Sin cambios: {len(self.skipped)} · "
            f"Fallidos: {len(self.failed)}",
            f"Fragmentos: {self.total_chunks} ({self.total_embedded} con vector)",
        ]
        if self.failed:
            lineas.append("\nErrores:")
            lineas.extend(f"  {r.summary()}" for r in self.failed)
        return "\n".join(lineas)


class IngestionPipeline:
    """Orquesta parseo, fragmentación, embedding y construcción del grafo."""

    def __init__(
        self,
        vector_store: VectorStore,
        knowledge_store: KnowledgeStore,
        *,
        parsers: ParserRegistry | None = None,
        chunker: Chunker | None = None,
        embeddings: EmbeddingProvider | None = None,
        extractor: EntityExtractor | None = None,
        llm_extractor: EntityExtractor | None = None,
        event_bus: Any | None = None,
    ) -> None:
        self._vectors = vector_store
        self._graph = knowledge_store
        self._parsers = parsers or ParserRegistry()
        self._chunker = chunker or Chunker()
        self._embeddings = embeddings or NullEmbeddingProvider()
        self._extractor = extractor or RuleBasedExtractor()
        self._llm_extractor = llm_extractor
        self._events = event_bus

    @property
    def embeddings_available(self) -> bool:
        return self._embeddings.available

    # --- API -----------------------------------------------------------

    def ingest_file(self, path: Path, *, force: bool = False) -> IngestionResult:
        """Ingiere un archivo. Nunca lanza: todo fallo vuelve en `error`.

        Es deliberado — el llamador típico es un lote o una tool, y en ambos
        casos un archivo ilegible es un dato a reportar, no una excepción que
        deba cortar el trabajo."""
        resultado = IngestionResult(locator=str(path))
        try:
            documento = self._parsers.parse(path)
        except ParserError as exc:
            resultado.error = str(exc)
            self._publish("knowledge.ingestion_failed", locator=str(path), error=str(exc))
            return resultado
        except Exception as exc:  # noqa: BLE001 — un parser roto no cancela el lote
            log.exception("[Ingestion] Fallo inesperado parseando %s", path)
            resultado.error = f"Error inesperado: {exc}"
            return resultado

        return self.ingest_document(documento, force=force)

    def ingest_document(self, document: SourceDocument, *, force: bool = False) -> IngestionResult:
        """Ingiere un `SourceDocument` ya parseado.

        Separado de `ingest_file` a propósito: permite ingerir cosas que no
        vienen de un archivo —una nota del vault, una conversación, una
        página web en la Fase 4— sin duplicar el pipeline."""
        resultado = IngestionResult(
            locator=document.provenance.locator,
            title=document.title,
            document_id=document.document_id,
        )

        huella_previa = self._vectors.fingerprint_for(document.provenance.locator)
        if huella_previa == document.fingerprint and not force:
            resultado.skipped = True
            resultado.reason = "sin cambios desde la última ingestión"
            return resultado

        fragmentos = self._chunker.chunk(document)
        if not fragmentos:
            resultado.error = "el documento no produjo ningún fragmento indexable"
            return resultado

        fragmentos, embebidos = self._embed(fragmentos)

        # Los fragmentos viejos se borran ANTES de escribir los nuevos: si el
        # documento se acortó, los sobrantes describirían texto que ya no
        # existe y el RAG los citaría igual.
        previo = self._vectors.document_by_locator(document.provenance.locator)
        if previo is not None:
            self._vectors.clear_document_chunks(previo["document_id"])

        self._vectors.upsert_document(document, chunk_count=len(fragmentos))
        self._vectors.upsert_chunks(
            fragmentos, model_name=self._embeddings.model_name if embebidos else None
        )

        extraccion = self._extract(document)
        nodos = self._materialize_entities(document, extraccion)
        relaciones = self._materialize_relations(document, extraccion, nodos)
        self._embed_nodes(list(nodos.values()))

        resultado.chunks = len(fragmentos)
        resultado.embedded = embebidos
        resultado.entities = len(nodos)
        resultado.relations = relaciones

        self._publish(
            "knowledge.document_ingested",
            locator=document.provenance.locator,
            title=document.title,
            chunks=resultado.chunks,
            embedded=resultado.embedded,
            entities=resultado.entities,
            relations=resultado.relations,
        )
        log.info("[Ingestion] %s", resultado.summary())
        return resultado

    def ingest_directory(
        self,
        directory: Path,
        *,
        recursive: bool = True,
        force: bool = False,
        max_files: int = 500,
        suffixes: set[str] | None = None,
    ) -> IngestionReport:
        """Ingiere una carpeta. Los archivos ilegibles se reportan y el lote
        continúa."""
        if not directory.is_dir():
            return IngestionReport(
                results=[IngestionResult(locator=str(directory), error=f"No es una carpeta: {directory}")]
            )

        reporte = IngestionReport()
        for archivo in self._walk(directory, recursive=recursive, suffixes=suffixes):
            if len(reporte.results) >= max_files:
                log.warning("[Ingestion] Límite de %d archivos alcanzado en %s", max_files, directory)
                break
            reporte.results.append(self.ingest_file(archivo, force=force))
        return reporte

    def stats(self) -> dict[str, Any]:
        return {
            "documents": self._vectors.count_documents(),
            "chunks": self._vectors.count_chunks(),
            "embedded_chunks": self._vectors.count_embedded(),
            "nodes": self._graph.count_nodes(),
            "relations": self._graph.count_relations(),
            "embedded_nodes": self._graph.count_embedded_nodes(),
            "embeddings_available": self.embeddings_available,
            "embedding_model": self._embeddings.model_name if self.embeddings_available else None,
        }

    def set_llm_extractor(self, extractor: EntityExtractor | None) -> None:
        """Cambia el extractor LLM en runtime. `None` desactiva la
        extracción LLM sin tocar el extractor base."""
        self._llm_extractor = extractor

    async def enhance_document_with_llm(self, document: SourceDocument) -> dict[str, int]:
        """Enriquece un documento ya ingerido con extracción LLM.

        El extractor LLM se corre *después* de la ingestión base para no
        bloquear el lote. Solo agrega entidades/relaciones nuevas; las que
        ya existen se quedan con su confianza original.

        Devuelve un dict con las cantidades agregadas, no un
        IngestionResult: esto es un enriquecimiento, no una ingestión."""
        if self._llm_extractor is None:
            return {"entities": 0, "relations": 0}

        # Solo extractores con extract_async (LLMEntityExtractor) se usan
        extract_fn = getattr(self._llm_extractor, "extract_async", None)
        if extract_fn is None or not callable(extract_fn):
            return {"entities": 0, "relations": 0}

        from app.knowledge.schema import Provenance, SourceType

        provenance = Provenance(type=SourceType.USER, locator=document.provenance.locator)
        try:
            llm_result = await extract_fn(document.text, provenance)
        except Exception as exc:  # noqa: BLE001
            log.warning("[Ingestion] Fallo en extracción LLM: %s", exc)
            return {"entities": 0, "relations": 0}

        entities_created = 0
        relations_created = 0

        for entidad in llm_result.entities:
            existentes = self._graph.find_by_key(entidad.entity_type, entidad.name)
            if existentes:
                continue
            proc = Provenance(
                type=document.provenance.type,
                locator=document.provenance.locator,
                label=document.provenance.label,
                excerpt=entidad.evidence,
            )
            nodo = KnowledgeNode(
                name=entidad.name,
                entity_type=entidad.entity_type,
                content=entidad.evidence,
                provenance=proc,
                confidence=entidad.confidence,
                kind=_KIND_BY_ENTITY.get(entidad.entity_type, MemoryKind.FACT),
                layer=MemoryLayer.GRAPH,
                importance=0.5,
            )
            self._graph.upsert_node(nodo)
            entities_created += 1

        # Las relaciones del LLM se materializan solo si ambos extremos
        # existen como nodos en el grafo.
        for relacion in llm_result.relations:
            origen_list = self._graph.find_by_key(EntityType.CONCEPT, relacion.source_name)
            destino_list = self._graph.find_by_key(EntityType.CONCEPT, relacion.target_name)
            # Buscar también como TECHNOLOGY y otros tipos
            if not origen_list:
                origen_list = self._graph.find_by_key(EntityType.TECHNOLOGY, relacion.source_name)
            if not destino_list:
                destino_list = self._graph.find_by_key(EntityType.TECHNOLOGY, relacion.target_name)
            if origen_list and destino_list:
                self._graph.add_relation(
                    Relationship(
                        source_id=origen_list[0].node_id,
                        target_id=destino_list[0].node_id,
                        type=relacion.relation_type,
                        provenance=Provenance(
                            type=document.provenance.type,
                            locator=document.provenance.locator,
                            label=document.provenance.label,
                        ),
                        confidence=relacion.confidence,
                    )
                )
                relations_created += 1

        return {"entities": entities_created, "relations": relations_created}

    # --- internos ------------------------------------------------------

    def _walk(self, directory: Path, *, recursive: bool, suffixes: set[str] | None):
        patron = "**/*" if recursive else "*"
        soportados = suffixes or set(self._parsers.supported_suffixes())
        for ruta in sorted(directory.glob(patron)):
            if not ruta.is_file():
                continue
            if any(parte in SKIPPED_DIRECTORIES for parte in ruta.parts):
                continue
            if ruta.name.startswith("."):
                continue
            if ruta.suffix.lower() not in soportados:
                continue
            yield ruta

    def _embed(self, chunks: list[DocumentChunk]) -> tuple[list[DocumentChunk], int]:
        """Calcula vectores si hay proveedor. Si falla a mitad, los fragmentos
        se guardan igual **sin** vector: perder la búsqueda vectorial de un
        documento es molesto; perder el documento entero es peor."""
        if not self._embeddings.available:
            return chunks, 0
        try:
            vectores = self._embeddings.embed([c.text for c in chunks])
        except EmbeddingsUnavailableError as exc:
            log.warning("[Ingestion] Sin embeddings (%s) — se indexa por palabra clave.", exc)
            return chunks, 0
        except Exception as exc:  # noqa: BLE001
            log.warning("[Ingestion] Fallo calculando embeddings: %s — se indexa sin vectores.", exc)
            return chunks, 0

        if len(vectores) != len(chunks):
            log.warning(
                "[Ingestion] El proveedor devolvió %d vectores para %d fragmentos — se descartan.",
                len(vectores), len(chunks),
            )
            return chunks, 0

        return [c.with_embedding(v) for c, v in zip(chunks, vectores)], len(chunks)

    def _embed_nodes(self, nodes: list[KnowledgeNode]) -> int:
        """Calcula el vector de los nodos tocados por esta ingestión.

        Es lo que habilita la similitud semántica del grafo, y se hace acá
        —incremental, unos pocos nodos por documento— en vez de con un
        reindexado global: el costo queda repartido y nunca hay un momento en
        que el usuario tenga que esperar a que se embeba todo el grafo.

        Si falla, los nodos quedan sin vector y el resto sigue: la similitud
        es una capacidad extra, no un requisito para tener el grafo.
        """
        if not nodes or not self._embeddings.available:
            return 0

        pendientes = [n for n in nodes if n.embedding is None]
        if not pendientes:
            return 0

        textos = [f"{n.name}. {n.content}".strip() for n in pendientes]
        try:
            vectores = self._embeddings.embed(textos)
        except Exception as exc:  # noqa: BLE001 — la similitud es opcional, el grafo no
            log.warning("[Ingestion] No se pudieron embeber los nodos: %s", exc)
            return 0

        if len(vectores) != len(pendientes):
            log.warning("[Ingestion] Vectores de nodo desalineados — se descartan.")
            return 0

        for nodo, vector in zip(pendientes, vectores):
            self._graph.upsert_node(nodo.with_update(embedding=tuple(vector)))
        return len(pendientes)

    def _extract(self, document: SourceDocument) -> ExtractionResult:
        try:
            return self._extractor.extract(document.text, document.provenance)
        except NotImplementedError:
            # Un extractor asíncrono (LLM) no se puede usar desde acá. Se
            # reporta y se sigue: el documento igual queda indexado.
            log.info("[Ingestion] El extractor configurado es asíncrono — sin extracción en este paso.")
            return ExtractionResult()
        except Exception as exc:  # noqa: BLE001
            log.warning("[Ingestion] Fallo extrayendo entidades de '%s': %s", document.title, exc)
            return ExtractionResult()

    def _materialize_entities(
        self, document: SourceDocument, extraccion: ExtractionResult
    ) -> dict[str, KnowledgeNode]:
        """Convierte entidades extraídas en nodos del grafo.

        Si el sujeto ya existe, se reutiliza el nodo en vez de crear uno
        nuevo: el grafo tiene que converger a un nodo por sujeto, no crecer
        un nodo por mención."""
        nodos: dict[str, KnowledgeNode] = {}

        # El contenido del nodo de documento es el arranque real del texto, no
        # una frase de relleno tipo "Documento ingerido desde X": ese nodo se
        # recupera como evidencia, y una evidencia que solo dice de dónde vino
        # ocupa un lugar en la respuesta sin aportar nada.
        documento_nodo = self._ensure_node(
            name=document.title,
            entity_type=EntityType.DOCUMENT,
            content=" ".join(document.text.split())[:_DOCUMENT_SUMMARY_CHARS],
            provenance=document.provenance,
            confidence=0.95,
            importance=0.4,
        )
        nodos[document.title.casefold()] = documento_nodo

        for entidad in extraccion.entities:
            procedencia = Provenance(
                type=document.provenance.type,
                locator=document.provenance.locator,
                label=document.provenance.label,
                excerpt=entidad.evidence,
            )
            nodo = self._ensure_node(
                name=entidad.name,
                entity_type=entidad.entity_type,
                content=entidad.evidence,
                provenance=procedencia,
                confidence=entidad.confidence,
                importance=0.5,
            )
            nodos[entidad.name.casefold()] = nodo
            # El documento MENCIONA la entidad: así "¿de dónde salió esto?"
            # tiene respuesta incluso para una entidad sin más relaciones.
            self._graph.add_relation(
                Relationship(
                    source_id=documento_nodo.node_id,
                    target_id=nodo.node_id,
                    type=RelationType.MENTIONS,
                    provenance=procedencia,
                    confidence=entidad.confidence,
                )
            )
        return nodos

    def _materialize_relations(
        self,
        document: SourceDocument,
        extraccion: ExtractionResult,
        nodos: dict[str, KnowledgeNode],
    ) -> int:
        creadas = 0
        for relacion in extraccion.relations:
            origen = nodos.get(relacion.source_name.casefold())
            destino = nodos.get(relacion.target_name.casefold())
            if origen is None or destino is None or origen.node_id == destino.node_id:
                continue
            self._graph.add_relation(
                Relationship(
                    source_id=origen.node_id,
                    target_id=destino.node_id,
                    type=relacion.relation_type,
                    provenance=Provenance(
                        type=document.provenance.type,
                        locator=document.provenance.locator,
                        label=document.provenance.label,
                        excerpt=relacion.evidence,
                    ),
                    confidence=relacion.confidence,
                )
            )
            creadas += 1
        return creadas

    def _ensure_node(
        self,
        *,
        name: str,
        entity_type: EntityType,
        content: str,
        provenance: Provenance,
        confidence: float,
        importance: float,
    ) -> KnowledgeNode:
        existentes = self._graph.find_by_key(entity_type, name)
        if existentes:
            # Reverificado: el sujeto volvió a aparecer en una fuente real,
            # así que su antigüedad se reinicia aunque el contenido no cambie.
            nodo = existentes[0].verified_now()
            self._graph.upsert_node(nodo)
            return nodo

        nodo = KnowledgeNode(
            name=name,
            entity_type=entity_type,
            provenance=provenance,
            content=content,
            kind=_KIND_BY_ENTITY.get(entity_type, MemoryKind.FACT),
            layer=MemoryLayer.GRAPH,
            confidence=confidence,
            importance=importance,
        )
        self._graph.upsert_node(nodo)
        return nodo

    def _publish(self, event_type: str, **payload: Any) -> None:
        if self._events is None:
            return
        try:
            from app.application.events import Event

            self._events.publish(Event(event_type, payload))
        except Exception:
            log.debug("No se pudo publicar '%s'.", event_type, exc_info=True)
