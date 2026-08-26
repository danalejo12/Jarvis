from __future__ import annotations

import pytest

from app.knowledge.embeddings import (
    DEFAULT_EMBEDDING_MODEL,
    EmbeddingsUnavailableError,
    LocalEmbeddingProvider,
    NullEmbeddingProvider,
    build_embedding_provider,
)
from tests.knowledge_doubles import DeterministicEmbeddingProvider


class TestNullProvider:
    def test_nunca_se_reporta_disponible(self):
        assert NullEmbeddingProvider().available is False
        assert NullEmbeddingProvider().dimensions == 0

    def test_falla_ruidosamente_en_vez_de_inventar_vectores(self):
        """Un vector de relleno no falla: se guarda, se recupera y se cita.
        Es preferible una excepción."""
        with pytest.raises(EmbeddingsUnavailableError):
            NullEmbeddingProvider().embed(["texto"])

    def test_el_mensaje_dice_que_instalar(self):
        with pytest.raises(EmbeddingsUnavailableError, match="pip install sentence-transformers"):
            NullEmbeddingProvider().embed(["texto"])

    def test_conserva_el_motivo(self):
        assert NullEmbeddingProvider("apagado por configuración").reason == "apagado por configuración"


class TestFactory:
    def test_apagado_no_intenta_cargar_nada(self):
        proveedor = build_embedding_provider(False)
        assert isinstance(proveedor, NullEmbeddingProvider)
        assert "false" in proveedor.reason.lower()

    def test_encendido_sin_libreria_degrada_a_null(self, monkeypatch):
        """Degradar es un modo de operación legítimo: no puede impedir que
        JARVIS arranque."""
        monkeypatch.setattr(LocalEmbeddingProvider, "available", property(lambda self: False))
        assert isinstance(build_embedding_provider(True), NullEmbeddingProvider)


class TestLocalProvider:
    def test_no_carga_el_modelo_al_construirse(self):
        """Cargar cuesta cientos de MB: construir el proveedor no debe."""
        proveedor = LocalEmbeddingProvider()
        assert proveedor._model is None

    def test_recuerda_el_fallo_y_no_reintenta(self, monkeypatch):
        """Reintentar una descarga de cientos de MB en cada consulta sería
        peor que no tener embeddings."""
        intentos = {"n": 0}

        def _falla(self):
            intentos["n"] += 1
            self._failed = True
            self._failure_reason = "sin red"
            return False

        monkeypatch.setattr(LocalEmbeddingProvider, "_load", _falla)
        proveedor = LocalEmbeddingProvider()
        assert proveedor.available is False
        assert proveedor.available is False
        assert intentos["n"] == 1

    def test_el_modelo_por_defecto_es_el_que_ya_usaba_el_proyecto(self):
        """Cambiar el modelo invalida todos los vectores ya guardados."""
        assert LocalEmbeddingProvider().model_name == DEFAULT_EMBEDDING_MODEL == "all-MiniLM-L6-v2"

    def test_embed_sin_modelo_lanza_con_el_motivo(self, monkeypatch):
        monkeypatch.setattr(LocalEmbeddingProvider, "available", property(lambda self: False))
        proveedor = LocalEmbeddingProvider()
        proveedor._failure_reason = "sin red"
        with pytest.raises(EmbeddingsUnavailableError, match="sin red"):
            proveedor.embed(["x"])

    def test_lista_vacia_no_llama_al_modelo(self):
        assert LocalEmbeddingProvider().embed([]) == []


class TestDoble:
    def test_es_determinista(self):
        proveedor = DeterministicEmbeddingProvider()
        assert proveedor.embed(["hola mundo"]) == proveedor.embed(["hola mundo"])

    def test_vectores_normalizados(self):
        vector = DeterministicEmbeddingProvider().embed_one("una frase de prueba")
        assert sum(v * v for v in vector) == pytest.approx(1.0, abs=1e-6)

    def test_texto_sin_palabras_no_devuelve_vector_cero(self):
        """El coseno con el vector cero está indefinido."""
        vector = DeterministicEmbeddingProvider().embed_one("...")
        assert any(v != 0.0 for v in vector)

    def test_embed_one_respeta_el_orden(self):
        proveedor = DeterministicEmbeddingProvider()
        assert proveedor.embed(["a", "b"])[1] == proveedor.embed_one("b")
