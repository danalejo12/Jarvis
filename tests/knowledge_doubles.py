"""Dobles de prueba para la capa de conocimiento.

`DeterministicEmbeddingProvider` vive **acá y no en `app/`** a propósito. Es
un embedding falso: proyecta un bag-of-words a un vector fijo. Sirve para
verificar el álgebra del vector store y la fusión de carriles del RAG sin
descargar cientos de MB de modelo, pero no captura significado. Ponerlo en
producción sería exactamente el "fake" que el proyecto prohíbe: daría
resultados plausibles y equivocados sin fallar nunca.
"""

from __future__ import annotations

import hashlib
import math
from typing import Sequence

from app.knowledge.embeddings import EmbeddingProvider, Vector


class DeterministicEmbeddingProvider(EmbeddingProvider):
    """Embedding léxico determinista, solo para tests.

    Cada palabra se hashea a una dimensión fija y suma 1 ahí. Dos textos con
    vocabulario compartido quedan cerca en coseno; textos sin palabras en
    común quedan ortogonales. Suficiente para probar recuperación, ranking y
    compatibilidad de dimensiones."""

    model_name = "deterministic-test"

    def __init__(self, dimensions: int = 64) -> None:
        self._dimensions = dimensions

    @property
    def available(self) -> bool:
        return True

    @property
    def dimensions(self) -> int:
        return self._dimensions

    def embed(self, texts: Sequence[str]) -> list[Vector]:
        return [self._one(t) for t in texts]

    def _one(self, text: str) -> Vector:
        vector = [0.0] * self._dimensions
        for palabra in text.lower().split():
            limpia = palabra.strip(".,;:()[]¿?¡!\"'")
            if not limpia:
                continue
            indice = int(hashlib.sha256(limpia.encode("utf-8")).hexdigest(), 16) % self._dimensions
            vector[indice] += 1.0
        norma = math.sqrt(sum(v * v for v in vector))
        if norma == 0.0:
            # Un texto sin palabras utilizables: se marca la última dimensión
            # para no devolver el vector cero, que rompería el coseno.
            vector[-1] = 1.0
            norma = 1.0
        return tuple(v / norma for v in vector)


class FailingEmbeddingProvider(EmbeddingProvider):
    """Proveedor que dice estar disponible y falla al embeber.

    Modela el caso real y desagradable: el modelo cargó, pero una llamada
    concreta revienta (memoria, tensor mal formado). El pipeline debe
    guardar los fragmentos igual, sin vector."""

    model_name = "failing-test"

    @property
    def available(self) -> bool:
        return True

    @property
    def dimensions(self) -> int:
        return 8

    def embed(self, texts: Sequence[str]) -> list[Vector]:
        raise RuntimeError("fallo simulado del modelo")


class MiscountingEmbeddingProvider(EmbeddingProvider):
    """Devuelve menos vectores que textos — desalineación silenciosa, que es
    el peor modo de fallo posible: asociaría el vector de un fragmento al
    texto de otro."""

    model_name = "miscounting-test"

    @property
    def available(self) -> bool:
        return True

    @property
    def dimensions(self) -> int:
        return 4

    def embed(self, texts: Sequence[str]) -> list[Vector]:
        return [(1.0, 0.0, 0.0, 0.0)] * max(0, len(texts) - 1)
