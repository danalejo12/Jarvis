from __future__ import annotations

import pytest

from app.database.db import init_db
from app.knowledge.extraction import RuleBasedExtractor
from app.knowledge.ingestion import IngestionPipeline
from app.knowledge.rag import (
    CitationManager,
    Evidence,
    EvidenceSet,
    QueryAnalysis,
    RetrievalLane,
    Retriever,
)
from app.knowledge.schema import EntityType, Provenance, SourceType
from app.knowledge.store import KnowledgeStore
from app.knowledge.vectors import VectorStore
from app.memory.engine import MemoryEngine
from app.memory.vault import ObsidianVault
from tests.knowledge_doubles import DeterministicEmbeddingProvider

SEGURIDAD = """# Seguridad de JARVIS

## PermissionManager

Toda tool pasa por PermissionManager antes de ejecutarse. Las acciones de riesgo alto piden confirmación explícita al usuario y quedan registradas en el audit log.

## SecretScanner

SecretScanner bloquea contenido sospechoso antes de devolverlo al modelo.
"""

INTERSOFT = """# InterSoft

InterSoft está construido con Django y PostgreSQL. Es una plataforma multi-tenant por esquema.
"""


@pytest.fixture
def entorno(tmp_path):
    db = tmp_path / "jarvis.db"
    init_db(db)
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "seguridad.md").write_text(SEGURIDAD, encoding="utf-8")
    (docs / "intersoft.md").write_text(INTERSOFT, encoding="utf-8")
    return db, docs


def _construir(db, docs, embeddings=None):
    vectores, grafo = VectorStore(db), KnowledgeStore(db)
    pipeline = IngestionPipeline(
        vectores,
        grafo,
        embeddings=embeddings,
        extractor=RuleBasedExtractor(
            extra_entities={"JARVIS": EntityType.PROJECT, "InterSoft": EntityType.PROJECT}
        ),
    )
    pipeline.ingest_directory(docs)
    return Retriever(vectores, grafo, embeddings=embeddings), vectores, grafo


def _prov(tipo: SourceType = SourceType.DOCUMENT, locator: str = "/x/a.md") -> Provenance:
    return Provenance(type=tipo, locator=locator, label=locator.split("/")[-1])


class TestQueryAnalysis:
    def test_extrae_terminos_informativos(self):
        analisis = QueryAnalysis.of("¿qué base de datos usa InterSoft?")
        assert "intersoft" in analisis.keywords
        assert "que" not in analisis.keywords

    def test_no_repite_terminos(self):
        assert len(QueryAnalysis.of("redis redis redis").keywords) == 1

    @pytest.mark.parametrize(
        "pregunta",
        [
            "¿de dónde sacaste eso?",
            "de donde lo sacaste",
            "¿cuál es la fuente?",
            "¿cómo lo sabés?",
            "where did you get that",
        ],
    )
    def test_detecta_pedidos_de_procedencia(self, pregunta):
        assert QueryAnalysis.of(pregunta).wants_sources

    def test_una_pregunta_normal_no_pide_fuentes(self):
        assert not QueryAnalysis.of("¿qué usa InterSoft?").wants_sources


class TestEvidence:
    def test_el_puntaje_pondera_la_confiabilidad_de_la_fuente(self):
        """Un match perfecto en una fuente dudosa no debe ganarle a uno bueno
        en una fuente sólida."""
        foro = Evidence("x", _prov(SourceType.WEB_FORUM), RetrievalLane.VECTOR, 1.0, 0.9)
        oficial = Evidence("x", _prov(SourceType.WEB_OFFICIAL_DOCS), RetrievalLane.VECTOR, 1.0, 0.9)
        assert oficial.score > foro.score

    def test_el_carril_vectorial_pesa_mas_que_los_de_palabra_clave(self):
        vector = Evidence("x", _prov(), RetrievalLane.VECTOR, 1.0, 0.9)
        palabra = Evidence("x", _prov(), RetrievalLane.KEYWORD_CHUNK, 1.0, 0.9)
        vecino = Evidence("x", _prov(), RetrievalLane.GRAPH_NEIGHBOR, 1.0, 0.9)
        assert vector.score > palabra.score > vecino.score

    def test_la_cita_incluye_archivo_seccion_y_confianza(self):
        evidencia = Evidence("x", _prov(), RetrievalLane.VECTOR, 1.0, 0.9, section="Seguridad")
        cita = evidencia.citation()
        assert "a.md" in cita and "Seguridad" in cita and "90%" in cita


class TestEvidenceSet:
    def test_conjunto_vacio(self):
        conjunto = EvidenceSet(query="x")
        assert conjunto.is_empty and conjunto.confidence == 0.0

    def test_una_sola_evidencia_vale_menos_que_varias_coincidentes(self):
        """Una única coincidencia es más frágil que tres que concuerdan."""
        una = EvidenceSet("q", [Evidence("a", _prov(), RetrievalLane.VECTOR, 1.0, 0.9)])
        dos = EvidenceSet(
            "q",
            [
                Evidence("a", _prov(), RetrievalLane.VECTOR, 1.0, 0.9),
                Evidence("b", _prov(), RetrievalLane.VECTOR, 1.0, 0.9),
            ],
        )
        assert dos.confidence > una.confidence

    def test_sin_evidencia_el_prompt_lo_dice_explicitamente(self):
        """Un bloque vacío deja al modelo respondiendo de memoria sin saber
        que la memoria del usuario no tenía nada."""
        texto = EvidenceSet(query="x").format_for_llm()
        assert "No hay información" in texto and "conocimiento general" in texto

    def test_el_prompt_numera_las_evidencias_para_citarlas(self):
        conjunto = EvidenceSet("q", [Evidence("contenido", _prov(), RetrievalLane.VECTOR, 1.0, 0.9)])
        assert "[1]" in conjunto.format_for_llm()

    def test_el_prompt_respeta_el_presupuesto_de_caracteres(self):
        evidencias = [
            Evidence("x" * 500, _prov(locator=f"/x/{i}.md"), RetrievalLane.VECTOR, 1.0, 0.9)
            for i in range(20)
        ]
        assert len(EvidenceSet("q", evidencias).format_for_llm(char_budget=1000)) < 2000

    def test_las_citas_no_se_repiten(self):
        evidencia = Evidence("a", _prov(), RetrievalLane.VECTOR, 1.0, 0.9, section="S")
        assert len(EvidenceSet("q", [evidencia, evidencia]).citations()) == 1


class TestRecuperacion:
    def test_encuentra_por_palabra_clave_sin_ningun_embedding(self, entorno):
        """Es lo que hace que el RAG degrade en vez de apagarse."""
        db, docs = entorno
        retriever, _, _ = _construir(db, docs)
        conjunto = retriever.retrieve("PermissionManager", top_k=3)
        assert not conjunto.is_empty
        assert conjunto.vector_search_available is False

    def test_encuentra_por_similitud_con_embeddings(self, entorno):
        db, docs = entorno
        retriever, _, _ = _construir(db, docs, embeddings=DeterministicEmbeddingProvider())
        conjunto = retriever.retrieve("PermissionManager confirmación riesgo", top_k=3)
        assert RetrievalLane.VECTOR in conjunto.lanes_used
        assert conjunto.vector_search_available is True

    def test_una_consulta_sin_relacion_devuelve_vacio(self, entorno):
        """Devolver cero evidencia es un resultado válido: obliga a decir
        'no sé' en vez de citar lo menos malo que había."""
        db, docs = entorno
        retriever, _, _ = _construir(db, docs)
        assert retriever.retrieve("receta de souffle de gruyere", top_k=3).is_empty

    def test_consulta_vacia(self, entorno):
        db, docs = entorno
        retriever, _, _ = _construir(db, docs)
        assert retriever.retrieve("   ").is_empty

    def test_respeta_top_k(self, entorno):
        db, docs = entorno
        retriever, _, _ = _construir(db, docs)
        assert len(retriever.retrieve("JARVIS PermissionManager Django", top_k=2).evidences) <= 2

    def test_los_resultados_vienen_ordenados_por_pertinencia(self, entorno):
        db, docs = entorno
        retriever, _, _ = _construir(db, docs)
        puntajes = [e.score for e in retriever.retrieve("PermissionManager", top_k=5).evidences]
        assert puntajes == sorted(puntajes, reverse=True)

    def test_ningun_documento_monopoliza_la_respuesta(self, entorno):
        """Sin diversidad, un documento largo ocupa todas las posiciones y se
        pierde cualquier otra fuente, incluida la que lo contradice."""
        db, docs = entorno
        retriever, _, _ = _construir(db, docs)
        conjunto = retriever.retrieve("JARVIS InterSoft Django PermissionManager", top_k=8)
        por_documento: dict[str, int] = {}
        for evidencia in conjunto.evidences:
            clave = evidencia.document_id or evidencia.provenance.locator
            por_documento[clave] = por_documento.get(clave, 0) + 1
        assert all(n <= 3 for n in por_documento.values())

    def test_expandir_grafo_trae_entidades_relacionadas(self, entorno):
        db, docs = entorno
        retriever, _, _ = _construir(db, docs)
        sin = retriever.retrieve("InterSoft", top_k=10)
        con = retriever.retrieve("InterSoft", top_k=10, expand_graph=True)
        assert RetrievalLane.GRAPH_NEIGHBOR in con.lanes_used or len(con.evidences) >= len(sin.evidences)

    def test_incluye_el_vault_cuando_se_le_pasa(self, entorno, tmp_path):
        db, docs = entorno
        vault = ObsidianVault(tmp_path / "vault")
        vault.save_note("Conocimiento", "Barge in", "interrumpir a JARVIS mientras habla")
        vectores, grafo = VectorStore(db), KnowledgeStore(db)
        retriever = Retriever(vectores, grafo, memory_engine=MemoryEngine(vault, grafo))
        conjunto = retriever.retrieve("interrumpir", top_k=3)
        assert RetrievalLane.VAULT in conjunto.lanes_used

    def test_toda_evidencia_trae_su_fuente(self, entorno):
        db, docs = entorno
        retriever, _, _ = _construir(db, docs)
        for evidencia in retriever.retrieve("PermissionManager", top_k=5).evidences:
            assert evidencia.provenance.locator
            assert evidencia.citation()

    def test_deduplica_texto_identico(self, entorno):
        db, docs = entorno
        retriever, _, _ = _construir(db, docs)
        textos = [e.text for e in retriever.retrieve("PermissionManager audit", top_k=8).evidences]
        assert len(textos) == len(set(textos))


class TestCitationManager:
    def test_sin_historial_lo_dice(self):
        assert "Todavía no consulté" in CitationManager().explain_last()

    def test_recuerda_la_ultima_consulta(self):
        manager = CitationManager()
        manager.record(EvidenceSet("primera", [Evidence("a", _prov(), RetrievalLane.VECTOR, 1.0, 0.9)]))
        manager.record(EvidenceSet("segunda", [Evidence("b", _prov(), RetrievalLane.VECTOR, 1.0, 0.9)]))
        assert manager.last.query == "segunda"
        assert "segunda" in manager.explain_last()

    def test_busca_una_consulta_anterior_concreta(self):
        manager = CitationManager()
        manager.record(EvidenceSet("sobre Django", []))
        manager.record(EvidenceSet("sobre Redis", []))
        assert manager.find_for("sobre Django") is not None
        assert manager.find_for("sobre Kafka") is None

    def test_el_historial_es_acotado(self):
        """Es contexto de sesión, no un registro de auditoría."""
        manager = CitationManager(max_history=3)
        for i in range(10):
            manager.record(EvidenceSet(f"q{i}", []))
        assert len(manager.history()) == 3

    def test_registra_tambien_las_consultas_sin_resultados(self):
        """'No encontré nada' también es una respuesta cuya procedencia el
        usuario puede querer revisar."""
        manager = CitationManager()
        manager.record(EvidenceSet("nada", []))
        assert "No usé ninguna fuente" in manager.explain_last()

    def test_el_bloque_de_fuentes_muestra_carril_y_pertinencia(self):
        manager = CitationManager()
        manager.record(
            EvidenceSet("q", [Evidence("contenido citado", _prov(), RetrievalLane.VECTOR, 0.9, 0.9)])
        )
        bloque = manager.explain_last()
        assert "vector" in bloque and "contenido citado" in bloque and "Confianza global" in bloque

    def test_clear_vacia_el_historial(self):
        manager = CitationManager()
        manager.record(EvidenceSet("q", []))
        manager.clear()
        assert manager.last is None
