from __future__ import annotations

import pytest

from app.application.events import Event, EventBus
from app.database.db import init_db
from app.knowledge.chunking import Chunker, ChunkingConfig
from app.knowledge.extraction import RuleBasedExtractor
from app.knowledge.ingestion import IngestionPipeline
from app.knowledge.schema import EntityType, RelationType
from app.knowledge.store import KnowledgeStore
from app.knowledge.vectors import VectorStore
from tests.knowledge_doubles import (
    DeterministicEmbeddingProvider,
    FailingEmbeddingProvider,
    MiscountingEmbeddingProvider,
)

ARQUITECTURA = """# Arquitectura de JARVIS

JARVIS usa Python y SQLite para el grafo de conocimiento.

## Seguridad

Toda tool pasa por PermissionManager antes de ejecutarse.

## Memoria

Se decidió usar SQLite en vez de Neo4j para no depender de un servicio externo.
"""


@pytest.fixture
def entorno(tmp_path):
    db = tmp_path / "jarvis.db"
    init_db(db)
    docs = tmp_path / "docs"
    docs.mkdir()
    return db, docs


def _pipeline(db, **kwargs) -> IngestionPipeline:
    kwargs.setdefault(
        "extractor",
        RuleBasedExtractor(extra_entities={"JARVIS": EntityType.PROJECT, "InterSoft": EntityType.PROJECT}),
    )
    return IngestionPipeline(VectorStore(db), KnowledgeStore(db), **kwargs)


class TestArchivoIndividual:
    def test_ingiere_y_reporta_numeros_reales(self, entorno):
        db, docs = entorno
        (docs / "arq.md").write_text(ARQUITECTURA, encoding="utf-8")
        resultado = _pipeline(db).ingest_file(docs / "arq.md")
        assert resultado.ok
        assert resultado.chunks == VectorStore(db).count_chunks()
        assert resultado.entities > 0

    def test_un_archivo_ilegible_devuelve_error_sin_lanzar(self, entorno):
        db, docs = entorno
        (docs / "roto.json").write_text("{no soy json}", encoding="utf-8")
        resultado = _pipeline(db).ingest_file(docs / "roto.json")
        assert not resultado.ok
        assert "JSON inválido" in resultado.error

    def test_archivo_inexistente(self, entorno):
        db, docs = entorno
        assert not _pipeline(db).ingest_file(docs / "fantasma.md").ok


class TestIdempotencia:
    def test_reingerir_sin_cambios_no_hace_nada(self, entorno):
        db, docs = entorno
        (docs / "arq.md").write_text(ARQUITECTURA, encoding="utf-8")
        pipeline = _pipeline(db)
        pipeline.ingest_file(docs / "arq.md")
        segundo = pipeline.ingest_file(docs / "arq.md")
        assert segundo.skipped
        assert segundo.chunks == 0

    def test_forzar_reingiere_igual(self, entorno):
        db, docs = entorno
        (docs / "arq.md").write_text(ARQUITECTURA, encoding="utf-8")
        pipeline = _pipeline(db)
        pipeline.ingest_file(docs / "arq.md")
        assert not pipeline.ingest_file(docs / "arq.md", force=True).skipped

    def test_un_archivo_modificado_se_reingiere(self, entorno):
        db, docs = entorno
        ruta = docs / "arq.md"
        ruta.write_text(ARQUITECTURA, encoding="utf-8")
        pipeline = _pipeline(db)
        pipeline.ingest_file(ruta)
        ruta.write_text(ARQUITECTURA + "\n## Nueva sección\n\nContenido nuevo con Redis.\n", encoding="utf-8")
        assert not pipeline.ingest_file(ruta).skipped

    def test_los_fragmentos_viejos_no_sobreviven_al_cambio(self, entorno):
        """Si el documento se acorta, los sobrantes describirían texto que ya
        no existe y el RAG los citaría igual."""
        db, docs = entorno
        ruta = docs / "n.md"
        ruta.write_text("# T\n\n" + "\n\n".join(f"Párrafo {i} con contenido." for i in range(30)), encoding="utf-8")
        # Chunker chico a propósito: con el tamaño por defecto el documento
        # entero entra en un solo fragmento y el test no probaría nada.
        pipeline = _pipeline(db, chunker=Chunker(ChunkingConfig(max_chars=200, overlap_chars=20)))
        pipeline.ingest_file(ruta)
        antes = VectorStore(db).count_chunks()

        ruta.write_text("# T\n\nAhora es corto.\n", encoding="utf-8")
        pipeline.ingest_file(ruta)
        despues = VectorStore(db).count_chunks()

        assert despues < antes
        assert VectorStore(db).search_text("Párrafo 29") == []

    def test_no_duplica_el_documento(self, entorno):
        db, docs = entorno
        (docs / "arq.md").write_text(ARQUITECTURA, encoding="utf-8")
        pipeline = _pipeline(db)
        pipeline.ingest_file(docs / "arq.md")
        pipeline.ingest_file(docs / "arq.md", force=True)
        assert VectorStore(db).count_documents() == 1


class TestEmbeddings:
    def test_sin_proveedor_indexa_igual_sin_vectores(self, entorno):
        """Perder la búsqueda vectorial es molesto; perder el documento es
        peor."""
        db, docs = entorno
        (docs / "arq.md").write_text(ARQUITECTURA, encoding="utf-8")
        resultado = _pipeline(db).ingest_file(docs / "arq.md")
        assert resultado.chunks > 0
        assert resultado.embedded == 0
        assert VectorStore(db).count_embedded() == 0

    def test_con_proveedor_calcula_vectores(self, entorno):
        db, docs = entorno
        (docs / "arq.md").write_text(ARQUITECTURA, encoding="utf-8")
        resultado = _pipeline(db, embeddings=DeterministicEmbeddingProvider()).ingest_file(docs / "arq.md")
        assert resultado.embedded == resultado.chunks
        assert VectorStore(db).count_embedded() == resultado.chunks

    def test_un_proveedor_que_falla_no_pierde_el_documento(self, entorno):
        db, docs = entorno
        (docs / "arq.md").write_text(ARQUITECTURA, encoding="utf-8")
        resultado = _pipeline(db, embeddings=FailingEmbeddingProvider()).ingest_file(docs / "arq.md")
        assert resultado.ok and resultado.chunks > 0 and resultado.embedded == 0

    def test_vectores_desalineados_se_descartan_enteros(self, entorno):
        """El peor modo de fallo posible: asociar el vector de un fragmento
        al texto de otro."""
        db, docs = entorno
        (docs / "arq.md").write_text(ARQUITECTURA, encoding="utf-8")
        resultado = _pipeline(db, embeddings=MiscountingEmbeddingProvider()).ingest_file(docs / "arq.md")
        assert resultado.embedded == 0
        assert VectorStore(db).count_embedded() == 0


class TestGrafo:
    @pytest.fixture
    def ingerido(self, entorno):
        db, docs = entorno
        (docs / "arq.md").write_text(ARQUITECTURA, encoding="utf-8")
        _pipeline(db).ingest_file(docs / "arq.md")
        return KnowledgeStore(db)

    def test_crea_nodos_de_tecnologia(self, ingerido):
        nombres = {n.name for n in ingerido.list_nodes(entity_type=EntityType.TECHNOLOGY)}
        assert {"Python", "SQLite"} <= nombres

    def test_crea_el_nodo_del_documento_con_contenido_util(self, ingerido):
        """El nodo del documento se recupera como evidencia: si solo dijera de
        dónde vino, ocuparía un lugar en la respuesta sin aportar nada."""
        documentos = ingerido.list_nodes(entity_type=EntityType.DOCUMENT)
        assert documentos
        assert "JARVIS" in documentos[0].content

    def test_relaciona_el_documento_con_lo_que_menciona(self, ingerido):
        documento = ingerido.list_nodes(entity_type=EntityType.DOCUMENT)[0]
        tipos = {r.type for r in ingerido.relations_for(documento.node_id, direction="out")}
        assert RelationType.MENTIONS in tipos

    def test_crea_las_relaciones_extraidas(self, ingerido):
        jarvis = ingerido.find_by_key(EntityType.PROJECT, "JARVIS")
        assert jarvis
        vecinos = {n.name for n in ingerido.neighbors(jarvis[0].node_id)}
        assert "Python" in vecinos

    def test_registra_la_decision(self, ingerido):
        assert ingerido.list_nodes(entity_type=EntityType.DECISION)

    def test_dos_documentos_convergen_al_mismo_nodo(self, entorno):
        """El grafo debe crecer un nodo por sujeto, no uno por mención."""
        db, docs = entorno
        (docs / "a.md").write_text("# A\n\nUsamos PostgreSQL.\n", encoding="utf-8")
        (docs / "b.md").write_text("# B\n\nTambién PostgreSQL acá.\n", encoding="utf-8")
        pipeline = _pipeline(db)
        pipeline.ingest_file(docs / "a.md")
        pipeline.ingest_file(docs / "b.md")
        assert len(KnowledgeStore(db).find_by_key(EntityType.TECHNOLOGY, "PostgreSQL")) == 1


class TestDirectorio:
    def test_un_archivo_roto_no_cancela_el_lote(self, entorno):
        db, docs = entorno
        (docs / "ok1.md").write_text("# Uno\n\nUsamos Redis.\n", encoding="utf-8")
        (docs / "ok2.md").write_text("# Dos\n\nUsamos Docker.\n", encoding="utf-8")
        (docs / "roto.json").write_text("{roto}", encoding="utf-8")
        reporte = _pipeline(db).ingest_directory(docs)
        assert len(reporte.ingested) == 2
        assert len(reporte.failed) == 1

    def test_saltea_carpetas_de_dependencias(self, entorno):
        """Indexar `node_modules/` no aporta conocimiento del usuario y
        multiplica por cien el índice."""
        db, docs = entorno
        (docs / "real.md").write_text("# Real\n\ncontenido\n", encoding="utf-8")
        for carpeta in ("node_modules", ".venv", "__pycache__"):
            sub = docs / carpeta
            sub.mkdir()
            (sub / "basura.md").write_text("# Basura\n\nno indexar\n", encoding="utf-8")
        reporte = _pipeline(db).ingest_directory(docs)
        assert len(reporte.results) == 1

    def test_saltea_archivos_ocultos(self, entorno):
        db, docs = entorno
        (docs / ".oculto.md").write_text("# X\n\ny\n", encoding="utf-8")
        assert _pipeline(db).ingest_directory(docs).results == []

    def test_ignora_extensiones_sin_parser(self, entorno):
        db, docs = entorno
        (docs / "imagen.png").write_bytes(b"\x89PNG")
        (docs / "nota.md").write_text("# N\n\ncuerpo\n", encoding="utf-8")
        assert len(_pipeline(db).ingest_directory(docs).results) == 1

    def test_respeta_el_limite_de_archivos(self, entorno):
        db, docs = entorno
        for i in range(10):
            (docs / f"n{i}.md").write_text(f"# N{i}\n\ncontenido {i}\n", encoding="utf-8")
        assert len(_pipeline(db).ingest_directory(docs, max_files=3).results) == 3

    def test_no_recursivo_ignora_subcarpetas(self, entorno):
        db, docs = entorno
        (docs / "raiz.md").write_text("# R\n\nx\n", encoding="utf-8")
        sub = docs / "sub"
        sub.mkdir()
        (sub / "hijo.md").write_text("# H\n\ny\n", encoding="utf-8")
        assert len(_pipeline(db).ingest_directory(docs, recursive=False).results) == 1

    def test_una_ruta_que_no_es_carpeta(self, entorno):
        db, docs = entorno
        reporte = _pipeline(db).ingest_directory(docs / "fantasma")
        assert len(reporte.failed) == 1


class TestEventos:
    def test_publica_ingestion_exitosa(self, entorno):
        db, docs = entorno
        (docs / "arq.md").write_text(ARQUITECTURA, encoding="utf-8")
        bus = EventBus()
        recibidos: list[Event] = []
        bus.subscribe("knowledge.document_ingested", recibidos.append)
        _pipeline(db, event_bus=bus).ingest_file(docs / "arq.md")
        assert len(recibidos) == 1
        assert recibidos[0].payload["chunks"] > 0

    def test_publica_los_fallos(self, entorno):
        db, docs = entorno
        (docs / "roto.json").write_text("{roto}", encoding="utf-8")
        bus = EventBus()
        recibidos: list[Event] = []
        bus.subscribe("knowledge.ingestion_failed", recibidos.append)
        _pipeline(db, event_bus=bus).ingest_file(docs / "roto.json")
        assert len(recibidos) == 1

    def test_sin_bus_no_falla(self, entorno):
        db, docs = entorno
        (docs / "arq.md").write_text(ARQUITECTURA, encoding="utf-8")
        assert _pipeline(db, event_bus=None).ingest_file(docs / "arq.md").ok


class TestEstadisticas:
    def test_reporta_el_estado_real(self, entorno):
        db, docs = entorno
        (docs / "arq.md").write_text(ARQUITECTURA, encoding="utf-8")
        pipeline = _pipeline(db, embeddings=DeterministicEmbeddingProvider())
        pipeline.ingest_file(docs / "arq.md")
        stats = pipeline.stats()
        assert stats["documents"] == 1
        assert stats["chunks"] == stats["embedded_chunks"] > 0
        assert stats["embeddings_available"] is True
        assert stats["embedding_model"] == "deterministic-test"

    def test_sin_embeddings_lo_dice(self, entorno):
        db, _ = entorno
        stats = _pipeline(db).stats()
        assert stats["embeddings_available"] is False
        assert stats["embedding_model"] is None


class TestFragmentacion:
    def test_un_documento_largo_produce_varios_fragmentos(self, entorno):
        db, docs = entorno
        (docs / "largo.md").write_text(
            "# Largo\n\n" + "\n\n".join(f"Párrafo {i} con bastante contenido real." for i in range(50)),
            encoding="utf-8",
        )
        pipeline = _pipeline(db, chunker=Chunker(ChunkingConfig(max_chars=300, overlap_chars=40)))
        assert pipeline.ingest_file(docs / "largo.md").chunks > 3
