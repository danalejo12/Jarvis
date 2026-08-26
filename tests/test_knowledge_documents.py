from __future__ import annotations

from pathlib import Path

import pytest

from app.knowledge.documents import (
    DocumentChunk,
    DocumentSection,
    SourceDocument,
    content_fingerprint,
    provenance_for_path,
)
from app.knowledge.schema import Provenance, SourceType


def _prov() -> Provenance:
    return Provenance(type=SourceType.DOCUMENT, locator="/docs/arq.md", label="arq.md")


class TestFingerprint:
    def test_ignora_diferencias_de_espaciado(self):
        assert content_fingerprint("hola   mundo") == content_fingerprint("hola mundo\n")

    def test_distingue_contenido_distinto(self):
        assert content_fingerprint("a") != content_fingerprint("b")


class TestSourceDocument:
    def test_titulo_vacio_es_rechazado(self):
        with pytest.raises(ValueError):
            SourceDocument(title="  ", text="x", provenance=_prov())

    def test_detecta_documento_vacio(self):
        assert SourceDocument(title="T", text="   \n ", provenance=_prov()).is_empty

    def test_la_huella_cambia_con_el_contenido(self):
        a = SourceDocument(title="T", text="uno", provenance=_prov())
        b = SourceDocument(title="T", text="dos", provenance=_prov())
        assert a.fingerprint != b.fingerprint


class TestDocumentChunk:
    def test_texto_vacio_es_rechazado(self):
        with pytest.raises(ValueError):
            DocumentChunk(document_id="d", text="   ", index=0, provenance=_prov())

    def test_indice_negativo_es_rechazado(self):
        with pytest.raises(ValueError):
            DocumentChunk(document_id="d", text="x", index=-1, provenance=_prov())

    def test_sin_embedding_es_none_no_ceros(self):
        """Un vector de relleno no falla: contamina en silencio."""
        chunk = DocumentChunk(document_id="d", text="x", index=0, provenance=_prov())
        assert chunk.embedding is None
        assert chunk.has_embedding is False

    def test_with_embedding_no_muta_el_original(self):
        chunk = DocumentChunk(document_id="d", text="x", index=0, provenance=_prov())
        conVector = chunk.with_embedding((0.1, 0.2))
        assert chunk.embedding is None
        assert conVector.embedding == (0.1, 0.2)
        assert conVector.chunk_id == chunk.chunk_id

    def test_locator_usa_la_seccion_cuando_existe(self):
        chunk = DocumentChunk(
            document_id="d", text="x", index=4, provenance=_prov(), section="3. Seguridad"
        )
        assert chunk.locator() == "arq.md › 3. Seguridad"

    def test_locator_cae_al_numero_de_fragmento(self):
        chunk = DocumentChunk(document_id="d", text="x", index=4, provenance=_prov())
        assert "fragmento 5" in chunk.locator()

    def test_preview_normaliza_y_recorta(self):
        chunk = DocumentChunk(
            document_id="d", text="una   frase\n\nlarga " * 30, index=0, provenance=_prov()
        )
        preview = chunk.preview(50)
        assert len(preview) <= 51 and "\n" not in preview and preview.endswith("…")


class TestProvenanceForPath:
    def test_el_codigo_se_marca_como_codigo(self):
        assert provenance_for_path(Path("/x/app/main.py")).type is SourceType.CODE

    def test_el_resto_se_marca_como_documento(self):
        assert provenance_for_path(Path("/x/notas.md")).type is SourceType.DOCUMENT

    def test_el_codigo_es_mas_confiable_que_un_documento(self):
        """El código es la verdad ejecutable del sistema; un documento puede
        estar desactualizado."""
        assert provenance_for_path(Path("/x/a.py")).trust >= provenance_for_path(Path("/x/a.md")).trust

    def test_conserva_el_nombre_como_etiqueta(self):
        assert provenance_for_path(Path("/x/y/informe.pdf")).label == "informe.pdf"


class TestDocumentSection:
    def test_label_cae_a_un_texto_util_si_no_hay_titulo(self):
        assert DocumentSection(title="   ", body="x").label == "(sin título)"
