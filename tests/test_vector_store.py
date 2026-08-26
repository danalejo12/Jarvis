from __future__ import annotations

import pytest

from app.database.db import init_db
from app.knowledge.documents import DocumentChunk, SourceDocument
from app.knowledge.schema import Provenance, SourceType
from app.knowledge.vectors import VectorStore
from tests.knowledge_doubles import DeterministicEmbeddingProvider


@pytest.fixture
def store(tmp_path) -> VectorStore:
    db = tmp_path / "jarvis.db"
    init_db(db)
    return VectorStore(db)


def _prov(locator: str = "/docs/a.md") -> Provenance:
    return Provenance(type=SourceType.DOCUMENT, locator=locator, label=locator.split("/")[-1])


def _doc(locator: str = "/docs/a.md", text: str = "contenido") -> SourceDocument:
    return SourceDocument(title="A", text=text, provenance=_prov(locator))


def _chunk(doc, index: int, text: str, embedding=None) -> DocumentChunk:
    return DocumentChunk(
        document_id=doc.document_id,
        text=text,
        index=index,
        provenance=doc.provenance,
        embedding=embedding,
    )


class TestDocumentos:
    def test_guarda_y_recupera_por_locator(self, store):
        doc = _doc()
        store.upsert_document(doc, chunk_count=3)
        guardado = store.document_by_locator("/docs/a.md")
        assert guardado["title"] == "A"
        assert guardado["chunk_count"] == 3

    def test_reingerir_actualiza_en_vez_de_duplicar(self, store):
        store.upsert_document(_doc(text="v1"))
        store.upsert_document(_doc(text="v2"))
        assert store.count_documents() == 1

    def test_la_huella_permite_detectar_cambios(self, store):
        store.upsert_document(_doc(text="v1"))
        huella1 = store.fingerprint_for("/docs/a.md")
        store.upsert_document(_doc(text="v2"))
        assert store.fingerprint_for("/docs/a.md") != huella1

    def test_locator_desconocido_no_tiene_huella(self, store):
        assert store.fingerprint_for("/no/existe.md") is None


class TestFragmentos:
    def test_guarda_con_y_sin_vector(self, store):
        doc = _doc()
        store.upsert_document(doc)
        store.upsert_chunks([_chunk(doc, 0, "sin vector")], model_name=None)
        store.upsert_chunks([_chunk(doc, 1, "con vector", (1.0, 0.0))], model_name="test")
        assert store.count_chunks() == 2
        assert store.count_embedded() == 1

    def test_reescribir_el_mismo_indice_actualiza(self, store):
        doc = _doc()
        store.upsert_chunks([_chunk(doc, 0, "v1")])
        store.upsert_chunks([_chunk(doc, 0, "v2")])
        assert store.count_chunks() == 1
        assert store.chunks_for_document(doc.document_id)[0].text == "v2"

    def test_el_vector_sobrevive_al_roundtrip(self, store):
        doc = _doc()
        store.upsert_chunks([_chunk(doc, 0, "x", (0.25, -0.5, 0.75))], model_name="test")
        recuperado = store.chunks_for_document(doc.document_id)[0]
        assert recuperado.embedding == pytest.approx((0.25, -0.5, 0.75))

    def test_los_fragmentos_vuelven_ordenados(self, store):
        doc = _doc()
        store.upsert_chunks([_chunk(doc, i, f"texto {i}") for i in (2, 0, 1)])
        assert [c.index for c in store.chunks_for_document(doc.document_id)] == [0, 1, 2]

    def test_lista_vacia_no_hace_nada(self, store):
        assert store.upsert_chunks([]) == 0


class TestBusquedaVectorial:
    @pytest.fixture
    def poblado(self, store):
        proveedor = DeterministicEmbeddingProvider()
        doc = _doc()
        store.upsert_document(doc)
        textos = [
            "PermissionManager autoriza cada tool antes de ejecutarse",
            "Whisper transcribe el audio del micrófono localmente",
            "El grafo de conocimiento se guarda en SQLite",
        ]
        vectores = proveedor.embed(textos)
        store.upsert_chunks(
            [_chunk(doc, i, t, v) for i, (t, v) in enumerate(zip(textos, vectores))],
            model_name=proveedor.model_name,
        )
        return store, proveedor

    def test_encuentra_el_fragmento_mas_parecido(self, poblado):
        store, proveedor = poblado
        resultados = store.search_vector(proveedor.embed_one("tool autoriza PermissionManager"), top_k=1)
        assert resultados
        assert "PermissionManager" in resultados[0][0].text

    def test_los_resultados_vienen_ordenados_por_puntaje(self, poblado):
        store, proveedor = poblado
        resultados = store.search_vector(proveedor.embed_one("grafo SQLite conocimiento"), top_k=3, min_score=0.0)
        puntajes = [s for _, s in resultados]
        assert puntajes == sorted(puntajes, reverse=True)

    def test_el_umbral_corta_el_ruido(self, poblado):
        """Sin umbral, cualquier consulta trae los top_k 'menos malos' y el
        LLM los cita como si fueran pertinentes."""
        store, proveedor = poblado
        sin_relacion = proveedor.embed_one("receta de souffle de queso gruyere")
        assert store.search_vector(sin_relacion, top_k=3, min_score=0.5) == []

    def test_ignora_vectores_de_otra_dimension(self, poblado):
        """Cambiar de modelo deja vectores incompatibles: compararlos daría
        un error de forma o, peor, un número sin sentido."""
        store, _ = poblado
        assert store.search_vector((1.0, 0.0), top_k=3, min_score=0.0) == []

    def test_sin_fragmentos_embebidos_devuelve_vacio(self, store):
        doc = _doc()
        store.upsert_chunks([_chunk(doc, 0, "sin vector")])
        assert store.search_vector((1.0, 0.0, 0.0), top_k=3) == []

    def test_vector_cero_devuelve_vacio(self, poblado):
        store, proveedor = poblado
        assert store.search_vector((0.0,) * proveedor.dimensions, top_k=3) == []

    def test_top_k_invalido(self, store):
        with pytest.raises(ValueError):
            store.search_vector((1.0,), top_k=0)


class TestBusquedaTextual:
    def test_funciona_sin_ningun_embedding(self, store):
        """Es lo que hace que el RAG degrade en vez de apagarse."""
        doc = _doc()
        store.upsert_chunks([_chunk(doc, 0, "El grafo se guarda en SQLite")])
        assert len(store.search_text("sqlite")) == 1

    def test_no_distingue_mayusculas(self, store):
        doc = _doc()
        store.upsert_chunks([_chunk(doc, 0, "PermissionManager")])
        assert len(store.search_text("permissionmanager")) == 1

    def test_sin_coincidencias_devuelve_vacio(self, store):
        doc = _doc()
        store.upsert_chunks([_chunk(doc, 0, "algo")])
        assert store.search_text("kafka") == []


class TestBorradoAcotado:
    def test_borra_solo_los_fragmentos_de_ese_documento(self, store):
        a, b = _doc("/docs/a.md"), _doc("/docs/b.md")
        store.upsert_chunks([_chunk(a, 0, "de a")])
        store.upsert_chunks([_chunk(b, 0, "de b")])
        assert store.clear_document_chunks(a.document_id) == 1
        assert store.count_chunks() == 1
        assert store.chunks_for_document(b.document_id)[0].text == "de b"

    def test_no_borra_el_documento_en_si(self, store):
        doc = _doc()
        store.upsert_document(doc)
        store.upsert_chunks([_chunk(doc, 0, "x")])
        store.clear_document_chunks(doc.document_id)
        assert store.count_documents() == 1


class TestMetricas:
    def test_reporta_los_modelos_usados(self, store):
        doc = _doc()
        store.upsert_chunks([_chunk(doc, 0, "x", (1.0, 0.0))], model_name="modelo-a")
        assert store.embedding_models() == ["modelo-a"]

    def test_base_vacia(self, store):
        assert (store.count_documents(), store.count_chunks(), store.count_embedded()) == (0, 0, 0)
