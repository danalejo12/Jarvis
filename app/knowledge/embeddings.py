"""Proveedores de embeddings.

Interfaz angosta a propósito, igual que `LLMProvider` o `Tool`: lo único que
el resto del sistema necesita saber es "dame vectores para estos textos" y
"¿estás disponible?".

**Sobre no inventar vectores.** Hay una tentación clara acá: cuando
`sentence-transformers` no está instalado, devolver algo —ceros, un hash
proyectado, cualquier cosa— para que "funcione". No se hace. Un vector
inventado no falla ruidosamente: se guarda, se recupera, se cita, y produce
resultados plausibles y equivocados para siempre. `NullEmbeddingProvider`
declara `available = False` y lanza si alguien insiste; el sistema entero
degrada a búsqueda por palabra clave y **lo dice**.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Sequence

from app.core.logging_setup import get_logger

log = get_logger("embeddings")

#: Modelo por defecto. Es el mismo que ya usaba `app/memory/semantic.py`
#: desde antes de esta fase — no se cambia el modelo por gusto: cambiarlo
#: invalida todos los vectores ya guardados.
DEFAULT_EMBEDDING_MODEL = "all-MiniLM-L6-v2"

Vector = tuple[float, ...]


class EmbeddingsUnavailableError(RuntimeError):
    """Se pidieron embeddings sin un proveedor real. El mensaje siempre dice
    qué instalar."""


class EmbeddingProvider(ABC):
    """Contrato de un proveedor de embeddings."""

    model_name: str = "none"

    @property
    @abstractmethod
    def available(self) -> bool:
        """`True` solo si `embed()` puede devolver vectores reales."""

    @property
    @abstractmethod
    def dimensions(self) -> int:
        """Tamaño del vector. `0` si el proveedor no está disponible."""

    @abstractmethod
    def embed(self, texts: Sequence[str]) -> list[Vector]:
        """Vectores para cada texto, en el mismo orden."""

    def embed_one(self, text: str) -> Vector:
        vectores = self.embed([text])
        if not vectores:
            raise EmbeddingsUnavailableError("El proveedor no devolvió ningún vector.")
        return vectores[0]


class NullEmbeddingProvider(EmbeddingProvider):
    """Proveedor honesto para cuando no hay embeddings.

    No es un mock ni un stub de conveniencia: es el comportamiento real y
    correcto del sistema sin `sentence-transformers`. Quien lo use sabe que
    no hay búsqueda vectorial, y el RAG cae a palabra clave + grafo, que
    siguen siendo reales."""

    model_name = "none"

    def __init__(self, reason: str = "sentence-transformers no está instalado") -> None:
        self._reason = reason

    @property
    def available(self) -> bool:
        return False

    @property
    def dimensions(self) -> int:
        return 0

    @property
    def reason(self) -> str:
        return self._reason

    def embed(self, texts: Sequence[str]) -> list[Vector]:
        raise EmbeddingsUnavailableError(
            f"No hay proveedor de embeddings disponible: {self._reason}. "
            "Instalá con: pip install sentence-transformers"
        )


class LocalEmbeddingProvider(EmbeddingProvider):
    """Embeddings locales con `sentence-transformers`.

    Local a propósito (sección 28, offline-first): el contenido de los
    documentos del usuario no sale de su máquina para convertirse en
    vectores. El modelo se carga de forma perezosa —en el primer `embed()`,
    no en el `__init__`— porque cargarlo cuesta cientos de MB y varios
    segundos, y construir el proveedor no debería costar eso.
    """

    def __init__(self, model_name: str = DEFAULT_EMBEDDING_MODEL, batch_size: int = 32) -> None:
        self.model_name = model_name
        self._batch_size = batch_size
        self._model: object | None = None
        self._dimensions = 0
        self._failed = False
        self._failure_reason = ""

    @property
    def available(self) -> bool:
        """Intenta cargar el modelo una sola vez. Un fallo se recuerda: no
        tiene sentido reintentar una descarga de cientos de MB en cada
        consulta."""
        if self._failed:
            return False
        if self._model is not None:
            return True
        return self._load()

    @property
    def dimensions(self) -> int:
        return self._dimensions if self.available else 0

    @property
    def failure_reason(self) -> str:
        return self._failure_reason

    def _load(self) -> bool:
        try:
            from sentence_transformers import SentenceTransformer
        except ImportError:
            self._failed = True
            self._failure_reason = "sentence-transformers no está instalado"
            log.warning(
                "[Embeddings] sentence-transformers no instalado — sin búsqueda vectorial. "
                "Instalá con: pip install sentence-transformers"
            )
            return False

        try:
            self._model = SentenceTransformer(self.model_name)
            self._dimensions = int(self._model.get_sentence_embedding_dimension())
            log.info(
                "[Embeddings] Modelo cargado: %s (%d dimensiones)", self.model_name, self._dimensions
            )
            return True
        except Exception as exc:  # noqa: BLE001 — descarga, disco, red: cualquier fallo degrada igual
            self._failed = True
            self._failure_reason = str(exc)
            log.warning("[Embeddings] No se pudo cargar '%s': %s", self.model_name, exc)
            return False

    def embed(self, texts: Sequence[str]) -> list[Vector]:
        if not texts:
            return []
        if not self.available:
            raise EmbeddingsUnavailableError(
                f"No se pudo cargar el modelo de embeddings: {self._failure_reason}"
            )
        vectores = self._model.encode(  # type: ignore[union-attr]
            list(texts), batch_size=self._batch_size, show_progress_bar=False
        )
        return [tuple(float(x) for x in vector) for vector in vectores]


def build_embedding_provider(enabled: bool, model_name: str = DEFAULT_EMBEDDING_MODEL) -> EmbeddingProvider:
    """Proveedor según configuración.

    Apagado devuelve `NullEmbeddingProvider` sin intentar cargar nada:
    activar embeddings tiene que ser una decisión explícita del usuario, no
    un efecto secundario de arrancar JARVIS."""
    if not enabled:
        return NullEmbeddingProvider("MEMORY_SEMANTIC_ENABLED=false")
    provider = LocalEmbeddingProvider(model_name)
    if not provider.available:
        return NullEmbeddingProvider(provider.failure_reason or "el modelo no se pudo cargar")
    return provider
