from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np

if TYPE_CHECKING:
    from app.memory.vault import Note

log = logging.getLogger(__name__)

_EMBEDDING_MODEL = "all-MiniLM-L6-v2"


@dataclass(frozen=True)
class SearchResult:
    note: Note
    score: float


@dataclass
class SemanticIndex:
    """Índice semántico para búsqueda en el vault de Obsidian.

    Usa sentence-transformers para generar embeddings y búsqueda por
    similitud coseno. Si sentence-transformers o faiss no están
    instalados, cae a búsqueda por substring (fallback transparente).
    """

    _model: object = field(default=None, repr=False)
    _index: object = field(default=None, repr=False)
    _notes: list[Note] = field(default_factory=list, repr=False)
    _embeddings: np.ndarray | None = field(default=None, repr=False)
    _available: bool = field(default=False, repr=False)

    def __post_init__(self) -> None:
        try:
            from sentence_transformers import SentenceTransformer
            self._model = SentenceTransformer(_EMBEDDING_MODEL)
            self._available = True
            log.info("[Semantic] Modelo de embeddings cargado: %s", _EMBEDDING_MODEL)
        except ImportError:
            self._model = None
            self._available = False
            log.warning(
                "[Semantic] sentence-transformers no instalado — "
                "búsqueda semántica deshabilitada (fallback a substring). "
                "Instala con: pip install sentence-transformers"
            )
        except Exception as exc:
            self._model = None
            self._available = False
            log.warning("[Semantic] Error cargando modelo: %s — fallback a substring", exc)

    @property
    def available(self) -> bool:
        return self._available

    def build(self, notes: list[Note]) -> None:
        """Construye el índice a partir de una lista de notas del vault."""
        self._notes = list(notes)
        if not self._available or not self._notes:
            self._embeddings = None
            return

        texts = [f"{n.title}\n{n.content}" for n in self._notes]
        self._embeddings = self._model.encode(texts, show_progress_bar=False)  # type: ignore[union-attr]
        log.info("[Semantic] Índice construido: %d notas", len(self._notes))

    def search(self, query: str, top_k: int = 5) -> list[SearchResult]:
        """Busca notas similares al query. Devuelve hasta `top_k` resultados.

        Si el índice semántico no está disponible, cae a búsqueda por
        substring sobre las notas cargadas.
        """
        if not self._notes:
            return []

        if not self._available or self._embeddings is None:
            return self._fallback_search(query, top_k)

        query_vec = self._model.encode([query])  # type: ignore[union-attr]
        # Similitud coseno manual (evita dependencia de faiss para datasets pequeños)
        norm_query = query_vec / np.linalg.norm(query_vec, axis=1, keepdims=True)
        norm_docs = self._embeddings / np.linalg.norm(self._embeddings, axis=1, keepdims=True)
        scores = np.dot(norm_docs, norm_query.T).flatten()

        top_indices = np.argsort(scores)[::-1][:top_k]
        return [
            SearchResult(note=self._notes[i], score=float(scores[i]))
            for i in top_indices
            if scores[i] > 0.1
        ]

    def _fallback_search(self, query: str, top_k: int) -> list[SearchResult]:
        """Búsqueda por substring cuando no hay embeddings disponibles."""
        query_lower = query.lower()
        resultados: list[SearchResult] = []
        for nota in self._notes:
            texto = f"{nota.title}\n{nota.content}".lower()
            if query_lower in texto:
                resultados.append(SearchResult(note=nota, score=1.0))
        return resultados[:top_k]


def build_semantic_index(vault_path: Path) -> SemanticIndex:
    """Build a semantic index from all notes in the vault."""
    from app.memory.vault import CATEGORIES, ObsidianVault

    vault = ObsidianVault(vault_path)
    all_notes: list[Note] = []
    for cat in CATEGORIES:
        for nombre in vault.list_notes(cat):
            _, titulo = nombre.split("/", 1)
            nota = vault.read_note(cat, titulo)
            if nota is not None:
                all_notes.append(nota)

    index = SemanticIndex()
    index.build(all_notes)
    return index
