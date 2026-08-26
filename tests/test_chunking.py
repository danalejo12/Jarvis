from __future__ import annotations

import pytest

from app.knowledge.chunking import Chunker, ChunkingConfig
from app.knowledge.documents import DocumentSection, SourceDocument
from app.knowledge.schema import Provenance, SourceType


def _doc(text: str, sections=()) -> SourceDocument:
    return SourceDocument(
        title="Doc",
        text=text,
        provenance=Provenance(type=SourceType.DOCUMENT, locator="/x/doc.md", label="doc.md"),
        sections=tuple(sections),
    )


class TestConfig:
    @pytest.mark.parametrize("kwargs", [{"max_chars": 0}, {"overlap_chars": -1}, {"min_chars": -5}])
    def test_valores_invalidos(self, kwargs):
        with pytest.raises(ValueError):
            ChunkingConfig(**kwargs)

    def test_solapamiento_mayor_o_igual_al_maximo_es_rechazado(self):
        """Con solapamiento >= tamaño el avance sería cero: bucle infinito."""
        with pytest.raises(ValueError, match="menor que max_chars"):
            ChunkingConfig(max_chars=100, overlap_chars=100)


class TestBasico:
    def test_documento_vacio_no_produce_fragmentos(self):
        assert Chunker().chunk(_doc("   \n  ")) == []

    def test_texto_corto_queda_en_un_solo_fragmento(self):
        fragmentos = Chunker().chunk(_doc("una frase corta"))
        assert len(fragmentos) == 1
        assert fragmentos[0].text == "una frase corta"
        assert fragmentos[0].index == 0

    def test_los_indices_son_consecutivos(self):
        chunker = Chunker(ChunkingConfig(max_chars=100, overlap_chars=10, min_chars=0))
        fragmentos = chunker.chunk(_doc("párrafo. " * 200))
        assert [f.index for f in fragmentos] == list(range(len(fragmentos)))


class TestLimites:
    def test_ningun_fragmento_supera_el_maximo(self):
        chunker = Chunker(ChunkingConfig(max_chars=200, overlap_chars=30, min_chars=0))
        texto = "\n\n".join(f"Párrafo número {i} con algo de contenido real." for i in range(40))
        assert all(len(f.text) <= 200 for f in chunker.chunk(_doc(texto)))

    def test_una_oracion_gigante_se_corta_sin_partir_palabras(self):
        chunker = Chunker(ChunkingConfig(max_chars=100, overlap_chars=0, min_chars=0))
        palabra = "supercalifragilisticoespialidoso"
        fragmentos = chunker.chunk(_doc(" ".join([palabra] * 30)))
        assert all(len(f.text) <= 100 for f in fragmentos)
        for fragmento in fragmentos:
            for token in fragmento.text.split():
                assert token == palabra

    def test_sin_solapamiento_no_se_repite_texto(self):
        chunker = Chunker(ChunkingConfig(max_chars=120, overlap_chars=0, min_chars=0))
        textos = [f.text for f in chunker.chunk(_doc("\n\n".join(f"Bloque {i}." for i in range(30))))]
        assert len(textos) == len(set(textos))

    def test_con_solapamiento_hay_continuidad_entre_fragmentos(self):
        chunker = Chunker(ChunkingConfig(max_chars=200, overlap_chars=60, min_chars=0))
        fragmentos = chunker.chunk(
            _doc("\n\n".join(f"Este es el párrafo número {i} del documento." for i in range(20)))
        )
        assert len(fragmentos) > 1
        # La cola del primero reaparece al principio del segundo.
        assert any(palabra in fragmentos[1].text for palabra in fragmentos[0].text.split()[-3:])

    def test_las_colas_cortas_se_pegan_al_fragmento_anterior(self):
        chunker = Chunker(ChunkingConfig(max_chars=150, overlap_chars=0, min_chars=100))
        fragmentos = chunker.chunk(_doc("A" * 140 + "\n\nfin."))
        assert all(len(f.text) >= 100 for f in fragmentos)


class TestSecciones:
    def test_ningun_fragmento_cruza_una_seccion(self):
        secciones = [
            DocumentSection(title="Seguridad", body="contenido de seguridad", level=2, start=0),
            DocumentSection(title="Memoria", body="contenido de memoria", level=2, start=50),
        ]
        fragmentos = Chunker().chunk(_doc("texto completo", secciones))
        assert {f.section for f in fragmentos} == {"Seguridad", "Memoria"}
        for fragmento in fragmentos:
            if fragmento.section == "Seguridad":
                assert "memoria" not in fragmento.text.lower()

    def test_el_titulo_de_la_seccion_entra_en_el_texto(self):
        """Que el embedding capture de qué trata la sección aunque el cuerpo
        nunca repita la palabra."""
        secciones = [DocumentSection(title="Seguridad", body="todo pasa por el gate", level=2)]
        fragmento = Chunker().chunk(_doc("x", secciones))[0]
        assert fragmento.text.startswith("Seguridad")

    def test_no_duplica_el_titulo_si_el_cuerpo_ya_lo_incluye(self):
        secciones = [DocumentSection(title="Memoria", body="Memoria del sistema", level=1)]
        assert Chunker().chunk(_doc("x", secciones))[0].text == "Memoria del sistema"

    def test_una_seccion_larga_se_fragmenta_conservando_su_nombre(self):
        secciones = [DocumentSection(title="Larga", body="frase. " * 300, level=1)]
        fragmentos = Chunker(ChunkingConfig(max_chars=200, overlap_chars=20)).chunk(_doc("x", secciones))
        assert len(fragmentos) > 1
        assert all(f.section == "Larga" for f in fragmentos)


class TestMetadatos:
    def test_los_fragmentos_heredan_procedencia_y_documento(self):
        documento = _doc("contenido cualquiera")
        fragmento = Chunker().chunk(documento)[0]
        assert fragmento.document_id == documento.document_id
        assert fragmento.provenance == documento.provenance

    def test_los_offsets_avanzan_con_texto_repetido(self):
        """Dos fragmentos con texto idéntico (tablas, logs) no deben reportar
        la misma posición."""
        chunker = Chunker(ChunkingConfig(max_chars=60, overlap_chars=0, min_chars=0))
        fragmentos = chunker.chunk(_doc("\n\n".join(["línea repetida exacta"] * 8)))
        inicios = [f.start for f in fragmentos]
        assert inicios == sorted(inicios)
        assert len(set(inicios)) == len(inicios)
