"""Cobertura de los bordes de la capa de conocimiento: chunking, embeddings,
extracción, grafo, vectores, RAG, ingestión, servicios y esquema.

Todo corre sobre SQLite en `tmp_path` y con proveedores de embeddings falsos
(`tests/knowledge_doubles.py` o un `sentence_transformers` falso en
`sys.modules`). Nunca se descarga un modelo."""

from __future__ import annotations

import sys
import types
from datetime import timedelta
from typing import Sequence

import numpy as np
import pytest

from app.database.db import init_db
from app.knowledge.chunking import Chunker, ChunkingConfig
from app.knowledge.documents import (
    DocumentChunk,
    DocumentSection,
    SourceDocument,
    provenance_for_path,
)
from app.knowledge.embeddings import (
    EmbeddingProvider,
    EmbeddingsUnavailableError,
    LocalEmbeddingProvider,
    NullEmbeddingProvider,
    build_embedding_provider,
)
from app.knowledge.extraction import (
    ExtractedEntity,
    ExtractedRelation,
    ExtractionResult,
    LLMEntityExtractor,
    RuleBasedExtractor,
)
from app.knowledge.galaxy import GalaxyBuilder, _UnionFind
from app.knowledge.ingestion import IngestionPipeline, IngestionResult
from app.knowledge.parsers import DocumentParser, ParserRegistry
from app.knowledge.rag import MAX_PER_DOCUMENT, Evidence, RetrievalLane, Retriever
from app.knowledge.schema import (
    ConflictReport,
    EntityType,
    KnowledgeNode,
    Provenance,
    RelationType,
    SourceType,
)
from app.knowledge.store import KnowledgeStore, nodes_by_id
from app.knowledge.vectors import VectorStore
from app.memory.projects import ProjectContext, ProjectMemory
from app.memory.vault import ObsidianVault
from tests.knowledge_doubles import DeterministicEmbeddingProvider, FailingEmbeddingProvider


# --- fixtures / helpers --------------------------------------------------------


@pytest.fixture
def db(tmp_path):
    ruta = tmp_path / "jarvis.db"
    init_db(ruta)
    return ruta


def _prov(locator: str = "/docs/a.md") -> Provenance:
    return Provenance(type=SourceType.DOCUMENT, locator=locator, label=locator.rsplit("/", 1)[-1])


def _doc(texto: str, titulo: str = "doc", locator: str = "/docs/a.md", **kw) -> SourceDocument:
    return SourceDocument(title=titulo, text=texto, provenance=_prov(locator), **kw)


class _ProveedorSinVectores(EmbeddingProvider):
    model_name = "vacio"

    @property
    def available(self) -> bool:
        return True

    @property
    def dimensions(self) -> int:
        return 3

    def embed(self, texts: Sequence[str]):
        return []


class _ProveedorNoDisponibleAlEmbeber(DeterministicEmbeddingProvider):
    """Dice estar disponible pero el modelo se cae con el error tipado."""

    def embed(self, texts):
        raise EmbeddingsUnavailableError("modelo descargado a medias")


class _FakeST:
    def __init__(self, name: str) -> None:
        if name == "roto":
            raise OSError("no hay disco")
        self.name = name

    def get_sentence_embedding_dimension(self) -> int:
        return 3

    def encode(self, texts, batch_size=32, show_progress_bar=False):
        return np.array([[len(t), 1.0, 0.0] for t in texts])


@pytest.fixture
def fake_st(monkeypatch):
    modulo = types.ModuleType("sentence_transformers")
    modulo.SentenceTransformer = _FakeST
    monkeypatch.setitem(sys.modules, "sentence_transformers", modulo)
    return modulo


# --- chunking ------------------------------------------------------------------


class TestChunking:
    def test_config_expuesta(self):
        cfg = ChunkingConfig(max_chars=100, overlap_chars=10, min_chars=5)
        assert Chunker(cfg).config is cfg

    def test_seccion_vacia_no_produce_fragmentos(self):
        doc = _doc(
            "Intro\n\ncuerpo real",
            sections=(DocumentSection(title="", body="   "), DocumentSection(title="Intro", body="cuerpo real")),
        )
        piezas = Chunker().chunk(doc)
        assert [p.text for p in piezas] == ["Intro\n\ncuerpo real"]
        assert piezas[0].index == 0 and piezas[0].section == "Intro"

    def test_parrafo_largo_se_baja_a_oraciones(self):
        cfg = ChunkingConfig(max_chars=60, overlap_chars=0, min_chars=0)
        texto = (
            "Primera oración que es corta. Segunda oración también corta aquí. "
            "Tercera oración para cerrar."
        )
        piezas = [c.text for c in Chunker(cfg).chunk(_doc(texto))]
        assert piezas == [
            "Primera oración que es corta.",
            "Segunda oración también corta aquí.",
            "Tercera oración para cerrar.",
        ]
        assert all(len(p) <= 60 for p in piezas)

    def test_un_solo_fragmento_tras_normalizar_espacios(self):
        # 14 caracteres > 10, pero al re-unir por palabras entra en uno solo.
        cfg = ChunkingConfig(max_chars=10, overlap_chars=0, min_chars=0)
        assert [c.text for c in Chunker(cfg).chunk(_doc("aaaa      bbbb"))] == ["aaaa bbbb"]

    def test_cola_corta_se_pega_al_anterior(self):
        # "bb\nbb" hace que el candidato se una con doble salto (no entra),
        # pero la cola "fin" sí entra pegada con un espacio.
        cfg = ChunkingConfig(max_chars=20, overlap_chars=0, min_chars=10)
        piezas = [c.text for c in Chunker(cfg).chunk(_doc("aaaaaaaaaa\n\nbb\nbb\n\nfin"))]
        assert piezas == ["aaaaaaaaaa bb\nbb fin"]

    def test_solapamiento_que_no_entra_se_omite(self):
        cfg = ChunkingConfig(max_chars=30, overlap_chars=20, min_chars=0)
        texto = "uno dos tres cuatro cinco seis\n\nsiete ocho nueve diez"
        piezas = [c.text for c in Chunker(cfg).chunk(_doc(texto))]
        # La cola "cuatro cinco seis" + el párrafo nuevo superaría 30: se omite.
        assert piezas == ["uno dos tres cuatro cinco seis", "siete ocho nueve diez"]


# --- embeddings ----------------------------------------------------------------


class TestEmbeddings:
    def test_embed_one_sin_vectores_es_error(self):
        with pytest.raises(EmbeddingsUnavailableError, match="ningún vector"):
            _ProveedorSinVectores().embed_one("hola")

    def test_proveedor_local_con_modelo_falso(self, fake_st):
        prov = LocalEmbeddingProvider("mini", batch_size=4)
        assert prov.available is True
        assert prov.available is True  # segunda vez: modelo ya cargado
        assert prov.dimensions == 3
        assert prov.embed([]) == []
        assert prov.embed(["ab", "abcd"]) == [(2.0, 1.0, 0.0), (4.0, 1.0, 0.0)]
        assert prov.failure_reason == ""

    def test_fallo_de_carga_se_recuerda(self, fake_st):
        prov = LocalEmbeddingProvider("roto")
        assert prov.available is False
        assert prov.failure_reason == "no hay disco"
        assert prov.dimensions == 0
        with pytest.raises(EmbeddingsUnavailableError, match="no hay disco"):
            prov.embed(["x"])

    def test_sin_libreria(self, monkeypatch):
        monkeypatch.setitem(sys.modules, "sentence_transformers", None)
        prov = LocalEmbeddingProvider()
        assert prov.available is False
        assert "no está instalado" in prov.failure_reason

    def test_build_provider(self, fake_st, monkeypatch):
        assert isinstance(build_embedding_provider(False), NullEmbeddingProvider)
        activo = build_embedding_provider(True, "mini")
        assert isinstance(activo, LocalEmbeddingProvider) and activo.model_name == "mini"
        caido = build_embedding_provider(True, "roto")
        assert isinstance(caido, NullEmbeddingProvider) and caido.reason == "no hay disco"


# --- extracción ------------------------------------------------------------------


class TestExtraction:
    def test_merge_conserva_la_mas_confiable(self):
        alta = ExtractedEntity("Python", EntityType.TECHNOLOGY, 0.9)
        baja = ExtractedEntity("python", EntityType.TECHNOLOGY, 0.4)
        unido = ExtractionResult(entities=[alta]).merge(ExtractionResult(entities=[baja]))
        assert unido.entities == [alta]

    def test_sin_lexico_no_hay_entidades(self):
        ext = RuleBasedExtractor(lexicon=())
        assert ext.extract("Django usa Python", _prov()).entities == []

    def test_objeto_repetido_no_duplica(self):
        res = RuleBasedExtractor().extract("Django usa Python y Python", _prov())
        rel = [(r.source_name, r.target_name) for r in res.relations]
        assert rel == [("Django", "Python")]

    def test_objeto_pegado_a_un_punto_se_resuelve_por_lexico_y_extra(self):
        ext = RuleBasedExtractor(extra_entities={"InterSoft": EntityType.PROJECT})
        res = ext.extract("Django usa .Python", _prov())
        assert [(r.source_name, r.target_name) for r in res.relations] == [("Django", "Python")]
        res2 = ext.extract("Django usa .InterSoft", _prov())
        assert [(r.source_name, r.target_name) for r in res2.relations] == [("Django", "InterSoft")]

    def test_llm_json_invalido_y_items_rotos(self):
        assert LLMEntityExtractor._parse("{no es json}", "").is_empty
        crudo = (
            '{"entities": [{"name": "  "}, {"type": "concept"}, {"name": "X", "type": "inventado"},'
            ' {"name": "Ok", "type": "concept", "confidence": 0.99}],'
            ' "relations": [{"source": "A"}, {"source": "A", "target": "B", "type": "nope"},'
            ' {"source": "A", "target": "B", "confidence": "x"},'
            ' {"source": "A", "target": "B", "type": "uses", "confidence": 0.9}]}'
        )
        res = LLMEntityExtractor._parse(crudo, "texto con Ok")
        assert [(e.name, e.confidence, e.evidence) for e in res.entities] == [("Ok", 0.75, "Ok")]
        assert [(r.source_name, r.target_name, r.relation_type, r.confidence) for r in res.relations] == [
            ("A", "B", RelationType.USES, 0.75)
        ]


# --- grafo / esquema / documentos ------------------------------------------------


class TestGrafoYEsquema:
    def test_union_find_comprime_caminos(self):
        uf = _UnionFind(["a", "b", "c"])
        uf.union("a", "b")  # b -> a
        uf.union("c", "a")  # a -> c
        assert uf._parent == {"a": "c", "b": "a", "c": "c"}
        assert uf.find("b") == "c"
        assert uf._parent["b"] == "c"  # camino comprimido
        uf.union("b", "c")  # misma raíz: no cambia nada
        assert uf._parent == {"a": "c", "b": "c", "c": "c"}

    def test_similar_sin_vector_con_proveedor_activo(self, db):
        store = KnowledgeStore(db)
        nodo = KnowledgeNode(name="Solo", entity_type=EntityType.CONCEPT, provenance=_prov())
        store.upsert_node(nodo)
        res = GalaxyBuilder(store, embeddings=DeterministicEmbeddingProvider()).similar_nodes(nodo.node_id)
        assert res["available"] is False
        assert "todavía no tiene vector" in res["reason"]

    def test_busqueda_sin_coincidencias_da_galaxia_vacia(self, db):
        store = KnowledgeStore(db)
        store.upsert_node(KnowledgeNode(name="Python", entity_type=EntityType.TECHNOLOGY, provenance=_prov()))
        snap = GalaxyBuilder(store).build(query="zzzinexistente")
        assert snap.is_empty and snap.nodes == []

    def test_mismas_tecnologias_no_son_conflicto(self, db):
        store = KnowledgeStore(db)
        assert store._has_semantic_conflict("Usamos PostgreSQL y Python", "PostgreSQL con python") is False
        a = KnowledgeNode(name="db", entity_type=EntityType.CONCEPT, provenance=_prov(), content="PostgreSQL")
        store.upsert_node(a)
        b = KnowledgeNode(name="db", entity_type=EntityType.CONCEPT, provenance=_prov(), content="Base: PostgreSQL")
        assert store.detect_conflict(b) is None

    def test_nodes_by_id(self):
        a = KnowledgeNode(name="A", entity_type=EntityType.CONCEPT, provenance=_prov())
        b = KnowledgeNode(name="B", entity_type=EntityType.CONCEPT, provenance=_prov())
        assert nodes_by_id([a, b]) == {a.node_id: a, b.node_id: b}

    def test_conflicto_sugiere_el_existente_si_es_mas_confiable(self):
        viejo = KnowledgeNode(name="X", entity_type=EntityType.CONCEPT, provenance=_prov(), confidence=0.9)
        nuevo = KnowledgeNode(name="X", entity_type=EntityType.CONCEPT, provenance=_prov(), confidence=0.2)
        assert ConflictReport(existing=viejo, incoming=nuevo).suggested is viejo

    def test_documento_to_dict_y_procedencia_explicita(self, tmp_path):
        doc = _doc("hola", titulo="T", metadata={"k": 1})
        d = doc.to_dict()
        assert d["document_id"] == doc.document_id and d["title"] == "T"
        assert d["metadata"] == {"k": 1} and d["provenance"]["locator"] == "/docs/a.md"
        prov = provenance_for_path(tmp_path / "x.py", SourceType.USER)
        assert prov.type is SourceType.USER and prov.label == "x.py"


# --- vectores ------------------------------------------------------------------


class TestVectores:
    def test_listado_y_fragmento_por_id(self, db):
        vs = VectorStore(db)
        doc = _doc("contenido", titulo="Uno")
        vs.upsert_document(doc, chunk_count=1)
        chunk = DocumentChunk(document_id=doc.document_id, text="contenido", index=0, provenance=doc.provenance)
        vs.upsert_chunks([chunk])

        assert [d["title"] for d in vs.list_documents()] == ["Uno"]
        assert vs.list_documents(limit=0) == []
        recuperado = vs.get_chunk(chunk.chunk_id)
        assert recuperado is not None and recuperado.text == "contenido"
        assert vs.get_chunk("no-existe") is None


# --- RAG -----------------------------------------------------------------------


class _MemoriaRota:
    def search(self, *a, **k):
        raise RuntimeError("vault inaccesible")


class TestRag:
    def _con_contenido(self, db, **kw) -> Retriever:
        vs, ks = VectorStore(db), KnowledgeStore(db)
        doc = _doc("SQLite guarda el grafo", titulo="arq")
        vs.upsert_document(doc, chunk_count=1)
        vs.upsert_chunks([DocumentChunk(document_id=doc.document_id, text="SQLite guarda el grafo",
                                        index=0, provenance=doc.provenance)])
        return Retriever(vs, ks, **kw)

    @pytest.mark.parametrize("proveedor", [_ProveedorNoDisponibleAlEmbeber(), FailingEmbeddingProvider()])
    def test_fallo_embebiendo_la_consulta_cae_a_palabra_clave(self, db, proveedor):
        r = self._con_contenido(db, embeddings=proveedor)
        res = r.retrieve("sqlite")
        assert RetrievalLane.VECTOR not in res.lanes_used
        assert RetrievalLane.KEYWORD_CHUNK in res.lanes_used
        assert res.evidences[0].text == "SQLite guarda el grafo"

    def test_vault_que_falla_no_rompe_la_consulta(self, db):
        res = self._con_contenido(db, memory_engine=_MemoriaRota()).retrieve("sqlite")
        assert RetrievalLane.VAULT not in res.lanes_used
        assert not res.is_empty

    def test_expansion_sin_vecinos_no_agrega_carril(self, db):
        res = self._con_contenido(db).retrieve("sqlite", expand_graph=True)
        assert RetrievalLane.GRAPH_NEIGHBOR not in res.lanes_used

    def test_rerank_descarta_vacias_y_limita_por_documento(self, db):
        r = Retriever(VectorStore(db), KnowledgeStore(db))
        mismas = [
            Evidence(text=f"texto {i}", provenance=_prov(), lane=RetrievalLane.KEYWORD_CHUNK,
                     raw_score=1.0 - i / 10, confidence=0.9, document_id="d1")
            for i in range(MAX_PER_DOCUMENT + 2)
        ]
        vacia = Evidence(text="   ", provenance=_prov(), lane=RetrievalLane.VECTOR, raw_score=9, confidence=1)
        seleccion = r._rerank([vacia, *mismas], top_k=10)
        assert [e.text for e in seleccion] == [f"texto {i}" for i in range(MAX_PER_DOCUMENT)]


# --- ingestión -------------------------------------------------------------------


class _ParserQueExplota(DocumentParser):
    def supports(self, path):
        return path.suffix == ".boom"

    def parse(self, path):
        raise RuntimeError("bug en el parser")


class _ExtractorFijo:
    def __init__(self, resultado=None, error: Exception | None = None):
        self._resultado = resultado or ExtractionResult()
        self._error = error

    def extract(self, text, provenance):
        if self._error:
            raise self._error
        return self._resultado


class _LLMFalso:
    def __init__(self, resultado=None, error=None):
        self._resultado, self._error = resultado, error
        self.llamadas = 0

    async def extract_async(self, text, provenance):
        self.llamadas += 1
        if self._error:
            raise self._error
        return self._resultado


class _BusRoto:
    def publish(self, event):
        raise RuntimeError("bus caído")


def _pipe(db, **kw) -> IngestionPipeline:
    return IngestionPipeline(VectorStore(db), KnowledgeStore(db), **kw)


class TestIngestion:
    def test_resumen_sin_fragmentos(self):
        assert IngestionResult(locator="/x/a.md", title="A").summary() == (
            "✓ A: 0 fragmentos, 0 entidades, 0 relaciones"
        )

    def test_parser_con_bug_se_reporta(self, db, tmp_path):
        ruta = tmp_path / "a.boom"
        ruta.write_text("x", encoding="utf-8")
        res = _pipe(db, parsers=ParserRegistry((_ParserQueExplota(),))).ingest_file(ruta)
        assert res.error == "Error inesperado: bug en el parser"
        assert not res.ok

    def test_documento_vacio_no_se_indexa(self, db):
        res = _pipe(db).ingest_document(_doc("   "))
        assert res.error == "el documento no produjo ningún fragmento indexable"
        assert VectorStore(db).count_documents() == 0

    def test_embeddings_no_disponibles_al_embeber(self, db):
        res = _pipe(db, embeddings=_ProveedorNoDisponibleAlEmbeber()).ingest_document(_doc("Usamos Python."))
        assert res.ok and res.chunks == 1 and res.embedded == 0

    def test_reingesta_forzada_no_reembebe_nodos(self, db):
        prov = DeterministicEmbeddingProvider()
        pipe = _pipe(db, embeddings=prov)
        doc = _doc("JARVIS usa Python.")
        pipe.ingest_document(doc)
        ks = KnowledgeStore(db)
        embebidos = ks.count_embedded_nodes()
        assert embebidos > 0
        assert pipe._embed_nodes(ks.nodes_with_embeddings()) == 0
        res = pipe.ingest_document(doc, force=True)
        assert res.ok and ks.count_embedded_nodes() == embebidos

    @pytest.mark.parametrize(
        "error", [NotImplementedError(), RuntimeError("regex rota")], ids=["async", "bug"]
    )
    def test_extractor_que_falla_no_impide_indexar(self, db, error):
        res = _pipe(db, extractor=_ExtractorFijo(error=error)).ingest_document(_doc("Usamos Python."))
        assert res.ok and res.chunks == 1
        # Solo el nodo del documento: la extracción aportó cero.
        assert res.entities == 1 and res.relations == 0

    def test_extractor_llm_como_extractor_base(self, db):
        res = _pipe(db, extractor=LLMEntityExtractor(provider=None)).ingest_document(_doc("Usamos Python."))
        assert res.ok and res.entities == 1

    def test_relaciones_con_extremos_desconocidos_se_descartan(self, db):
        extraccion = ExtractionResult(
            entities=[ExtractedEntity("Python", EntityType.TECHNOLOGY, 0.8)],
            relations=[
                ExtractedRelation("Fantasma", "Python", RelationType.USES, 0.7),
                ExtractedRelation("Python", "python", RelationType.USES, 0.7),
            ],
        )
        res = _pipe(db, extractor=_ExtractorFijo(extraccion)).ingest_document(_doc("Python."))
        assert res.entities == 2 and res.relations == 0

    def test_bus_de_eventos_roto_no_rompe_la_ingestion(self, db):
        res = _pipe(db, event_bus=_BusRoto()).ingest_document(_doc("Usamos Python."))
        assert res.ok


class TestEnriquecimientoLLM:
    async def test_extractor_sin_extract_async(self, db):
        pipe = _pipe(db, llm_extractor=RuleBasedExtractor())
        assert await pipe.enhance_document_with_llm(_doc("x")) == {"entities": 0, "relations": 0}

    async def test_extractor_que_lanza(self, db):
        pipe = _pipe(db, llm_extractor=_LLMFalso(error=RuntimeError("timeout")))
        assert await pipe.enhance_document_with_llm(_doc("x")) == {"entities": 0, "relations": 0}

    async def test_crea_entidades_nuevas_y_relaciones_entre_conceptos(self, db):
        ks = KnowledgeStore(db)
        ks.upsert_node(KnowledgeNode(name="Python", entity_type=EntityType.TECHNOLOGY, provenance=_prov()))
        resultado = ExtractionResult(
            entities=[
                ExtractedEntity("Python", EntityType.TECHNOLOGY, 0.7),  # ya existe: se salta
                ExtractedEntity("Memoria", EntityType.CONCEPT, 0.7, evidence="Memoria"),
                ExtractedEntity("Grafo", EntityType.CONCEPT, 0.7, evidence="Grafo"),
            ],
            relations=[
                ExtractedRelation("Memoria", "Grafo", RelationType.PART_OF, 0.6),
                ExtractedRelation("Memoria", "Python", RelationType.USES, 0.6),
                ExtractedRelation("Python", "Grafo", RelationType.RELATED_TO, 0.6),
                ExtractedRelation("Nadie", "Grafo", RelationType.USES, 0.6),
            ],
        )
        llm = _LLMFalso(resultado)
        pipe = _pipe(db, llm_extractor=llm)

        agregado = await pipe.enhance_document_with_llm(_doc("Memoria y Grafo con Python"))

        assert agregado == {"entities": 2, "relations": 3}
        assert llm.llamadas == 1
        memoria = ks.find_by_key(EntityType.CONCEPT, "Memoria")[0]
        vecinos = {n.name for n in ks.neighbors(memoria.node_id)}
        assert {"Grafo", "Python"} <= vecinos
        assert ks.count_relations() == 3


# --- servicios -------------------------------------------------------------------


class TestServicios:
    def test_semantica_pedida_sin_libreria_y_con_llm(self, tmp_path, monkeypatch):
        from app.knowledge.services import build_knowledge_services
        from tests.test_memory_factory import _settings

        monkeypatch.setitem(sys.modules, "sentence_transformers", None)
        servicios = build_knowledge_services(
            _settings(tmp_path, memory_semantic_enabled=True),
            ObsidianVault(tmp_path / "vault"),
            llm_provider=object(),
        )
        assert isinstance(servicios.llm_extractor, LLMEntityExtractor)
        assert servicios.vector_search_available is False
        estado = servicios.status()
        assert "no está instalado" in estado["embeddings_reason"]

    def test_status_con_embeddings_disponibles_no_da_razon(self, tmp_path, fake_st):
        from app.knowledge.services import build_knowledge_services
        from tests.test_memory_factory import _settings

        servicios = build_knowledge_services(
            _settings(tmp_path, memory_semantic_enabled=True), ObsidianVault(tmp_path / "vault")
        )
        estado = servicios.status()
        assert estado["embeddings_available"] is True
        assert "embeddings_reason" not in estado
        assert servicios.llm_extractor is None


# --- proyectos -------------------------------------------------------------------


class TestProyectos:
    def test_prompt_block_solo_con_lo_que_hay(self):
        assert ProjectContext(name="P", tasks=("t1",)).prompt_block() == (
            "## Proyecto activo: P\n\n**Tareas pendientes:**\n\n- t1"
        )
        bloque = ProjectContext(name="P", decisions=("d",), documents=("a.md",)).prompt_block()
        assert "**Documentos:** a.md" in bloque and "Tecnologías" not in bloque

    def test_contexto_ignora_relaciones_huerfanas_y_tipos_ajenos(self, db, tmp_path):
        from app.knowledge.schema import Relationship

        ks = KnowledgeStore(db)
        memoria = ProjectMemory(ObsidianVault(tmp_path / "vault"), ks)
        proyecto = memoria.ensure_project("InterSoft", "SaaS")
        concepto = KnowledgeNode(name="Multi-tenant", entity_type=EntityType.CONCEPT, provenance=_prov())
        ks.upsert_node(concepto)
        for destino in (concepto.node_id, "id-que-no-existe"):
            ks.add_relation(Relationship(source_id=proyecto.node_id, target_id=destino,
                                         type=RelationType.RELATED_TO, provenance=_prov()))
        memoria.add_technology("InterSoft", "Django")

        ctx = memoria.get_context("InterSoft")
        assert ctx.technologies == ("Django",)
        assert ctx.decisions == () and ctx.tasks == () and ctx.documents == ()


# --- bordes restantes ------------------------------------------------------------


class TestBordesRestantes:
    def test_i_sin_punto_se_reconoce_pero_no_tiene_categoria(self, db):
        """`re.IGNORECASE` hace coincidir la `ı` turca con `i`, pero su
        casefold no está en el léxico: el término se extrae y no cuenta para
        ninguna categoría, así que no puede generar conflicto."""
        from app.knowledge.store import _extract_key_terms

        assert _extract_key_terms("Usamos SQLıte") == {"sqlıte"}
        store = KnowledgeStore(db)
        assert store._has_semantic_conflict("Usamos SQLıte", "Usamos PostgreSQL") is False
        assert store._has_semantic_conflict("Usamos PostgreSQL", "Usamos SQLıte") is False

    def test_similar_sin_otros_nodos_con_vector(self, db):
        store = KnowledgeStore(db)
        nodo = KnowledgeNode(name="Unico", entity_type=EntityType.CONCEPT, provenance=_prov(),
                             embedding=(1.0, 0.0))
        store.upsert_node(nodo)
        res = GalaxyBuilder(store, embeddings=DeterministicEmbeddingProvider()).similar_nodes(nodo.node_id)
        assert res == {"available": False, "reason": "No hay otros nodos con vector para comparar.",
                       "results": []}

    def test_prompt_block_con_repositorios(self):
        bloque = ProjectContext(name="P", description="d", repositories=("git/a", "git/b")).prompt_block()
        assert "**Repositorios:** git/a, git/b" in bloque

    async def test_llm_proveedor_caido_no_aporta_entidades(self):
        class _Caido:
            async def generate(self, mensajes):
                raise ConnectionError("sin red")

        res = await LLMEntityExtractor(_Caido()).extract_async("Python", _prov())
        assert res.is_empty


# --- Chunker: guardas de las funciones auxiliares ------------------------------
# El flujo normal (texto ya recortado) no las alcanza, pero cada auxiliar
# tiene que ser robusta a su caso límite si se la llama directo.


def test_atomic_units_skips_empty_paragraphs_and_splits_sentences():
    chunker = Chunker(ChunkingConfig(max_chars=20, overlap_chars=0))
    largo = "Primera oración.   Segunda oración.  "

    assert chunker._atomic_units("corto\n\n   \n\n") == ["corto"]
    assert chunker._atomic_units(largo) == ["Primera oración.", "Segunda oración."]


def test_split_by_words_on_empty_text_returns_nothing():
    assert Chunker(ChunkingConfig(max_chars=20, overlap_chars=0))._split_by_words("   ") == []


def test_split_handles_text_without_atomic_units(monkeypatch):
    chunker = Chunker(ChunkingConfig(max_chars=5, overlap_chars=0))
    monkeypatch.setattr(chunker, "_atomic_units", lambda texto: [])

    assert chunker._split("texto más largo que el máximo") == []
