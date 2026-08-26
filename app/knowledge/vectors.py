"""Almacén de documentos, fragmentos y vectores.

Los embeddings se guardan como `BLOB` de `float32` junto al fragmento, en la
misma base SQLite que todo lo demás. Nada de un servicio vectorial aparte:
para el volumen de un Second Brain personal (miles a decenas de miles de
fragmentos), un producto punto con NumPy sobre una matriz en memoria tarda
milisegundos, y evita depender de un servidor que hay que instalar, arrancar
y mantener.

Si algún día el volumen lo justifica, `VectorStore` es la única clase que
cambia: nadie más habla SQL ni toca vectores directamente.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import numpy as np

from app.core.logging_setup import get_logger
from app.database.db import connect
from app.knowledge.documents import DocumentChunk, SourceDocument
from app.knowledge.embeddings import Vector
from app.knowledge.schema import Provenance

log = get_logger("vector_store")

#: Los vectores se guardan en float32: la mitad de espacio que float64 y una
#: pérdida de precisión irrelevante para similitud coseno.
_DTYPE = np.float32


def _pack(vector: Vector) -> bytes:
    return np.asarray(vector, dtype=_DTYPE).tobytes()


def _unpack(blob: bytes) -> np.ndarray:
    return np.frombuffer(blob, dtype=_DTYPE)


class VectorStore:
    """Persistencia de documentos ingeridos, sus fragmentos y sus vectores."""

    def __init__(self, database_path: Path) -> None:
        self._database_path = database_path

    # --- documentos ----------------------------------------------------

    def upsert_document(self, document: SourceDocument, chunk_count: int = 0) -> None:
        """Registra el documento. La clave natural es el `locator` (la ruta):
        reingerir el mismo archivo actualiza su fila en vez de duplicarla."""
        with connect(self._database_path) as conn:
            conn.execute(
                """
                INSERT INTO knowledge_documents (
                    document_id, title, media_type, locator, fingerprint,
                    provenance, metadata, chunk_count, ingested_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(locator) DO UPDATE SET
                    document_id=excluded.document_id,
                    title=excluded.title,
                    media_type=excluded.media_type,
                    fingerprint=excluded.fingerprint,
                    provenance=excluded.provenance,
                    metadata=excluded.metadata,
                    chunk_count=excluded.chunk_count,
                    ingested_at=excluded.ingested_at
                """,
                (
                    document.document_id,
                    document.title,
                    document.media_type,
                    document.provenance.locator,
                    document.fingerprint,
                    json.dumps(document.provenance.to_dict(), ensure_ascii=False),
                    json.dumps(document.metadata, ensure_ascii=False),
                    chunk_count,
                    document.ingested_at.isoformat(),
                ),
            )
            conn.commit()

    def document_by_locator(self, locator: str) -> dict | None:
        with connect(self._database_path) as conn:
            fila = conn.execute(
                "SELECT * FROM knowledge_documents WHERE locator = ?", (locator,)
            ).fetchone()
        return dict(fila) if fila is not None else None

    def fingerprint_for(self, locator: str) -> str | None:
        """Huella del contenido ya ingerido para esa ruta.

        Es la base de la idempotencia: si coincide con la del archivo actual,
        no hay nada que reingerir y —sobre todo— nada que reembeber, que es
        la parte cara."""
        documento = self.document_by_locator(locator)
        return documento["fingerprint"] if documento else None

    def list_documents(self, limit: int = 100) -> list[dict]:
        with connect(self._database_path) as conn:
            filas = conn.execute(
                "SELECT * FROM knowledge_documents ORDER BY ingested_at DESC LIMIT ?", (limit,)
            ).fetchall()
        return [dict(f) for f in filas]

    def clear_document_chunks(self, document_id: str) -> int:
        """Borra los fragmentos de UN documento y devuelve cuántos borró.

        Único borrado de datos en toda la capa de conocimiento, y es
        necesario: cuando un archivo cambia, sus fragmentos viejos describen
        contenido que ya no existe. Dejarlos convertiría al RAG en una
        fuente de citas a texto que el usuario ya borró. El alcance está
        acotado a ese `document_id` — nunca a una tabla entera."""
        with connect(self._database_path) as conn:
            cursor = conn.execute("DELETE FROM knowledge_chunks WHERE document_id = ?", (document_id,))
            conn.commit()
            return cursor.rowcount

    # --- fragmentos ----------------------------------------------------

    def upsert_chunks(self, chunks: list[DocumentChunk], model_name: str | None = None) -> int:
        """Guarda fragmentos con o sin vector. Devuelve cuántos guardó."""
        if not chunks:
            return 0
        filas = [
            (
                c.chunk_id,
                c.document_id,
                c.index,
                c.text,
                c.section,
                c.start,
                c.end,
                c.fingerprint,
                json.dumps(c.provenance.to_dict(), ensure_ascii=False),
                json.dumps(c.metadata, ensure_ascii=False),
                _pack(c.embedding) if c.embedding is not None else None,
                model_name if c.embedding is not None else None,
                len(c.embedding) if c.embedding is not None else None,
            )
            for c in chunks
        ]
        with connect(self._database_path) as conn:
            conn.executemany(
                """
                INSERT INTO knowledge_chunks (
                    chunk_id, document_id, chunk_index, text, section,
                    start_offset, end_offset, fingerprint, provenance, metadata,
                    embedding, embedding_model, embedding_dim
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(document_id, chunk_index) DO UPDATE SET
                    chunk_id=excluded.chunk_id,
                    text=excluded.text,
                    section=excluded.section,
                    start_offset=excluded.start_offset,
                    end_offset=excluded.end_offset,
                    fingerprint=excluded.fingerprint,
                    provenance=excluded.provenance,
                    metadata=excluded.metadata,
                    embedding=excluded.embedding,
                    embedding_model=excluded.embedding_model,
                    embedding_dim=excluded.embedding_dim
                """,
                filas,
            )
            conn.commit()
        return len(filas)

    def get_chunk(self, chunk_id: str) -> DocumentChunk | None:
        with connect(self._database_path) as conn:
            fila = conn.execute(
                "SELECT * FROM knowledge_chunks WHERE chunk_id = ?", (chunk_id,)
            ).fetchone()
        return self._chunk_from_row(fila) if fila is not None else None

    def chunks_for_document(self, document_id: str) -> list[DocumentChunk]:
        with connect(self._database_path) as conn:
            filas = conn.execute(
                "SELECT * FROM knowledge_chunks WHERE document_id = ? ORDER BY chunk_index",
                (document_id,),
            ).fetchall()
        return [self._chunk_from_row(f) for f in filas]

    # --- búsqueda ------------------------------------------------------

    def search_vector(
        self, query_vector: Vector, top_k: int = 5, *, min_score: float = 0.15
    ) -> list[tuple[DocumentChunk, float]]:
        """Similitud coseno contra todos los fragmentos con vector.

        `min_score` corta el ruido: sin umbral, una consulta sin nada
        relacionado igual devuelve los `top_k` fragmentos "menos malos" y el
        LLM los cita como si fueran pertinentes. Es preferible devolver
        cero resultados y decir que no se sabe."""
        if top_k <= 0:
            raise ValueError("top_k debe ser mayor que cero.")

        consulta = np.asarray(query_vector, dtype=_DTYPE)
        norma_consulta = float(np.linalg.norm(consulta))
        if norma_consulta == 0.0:
            return []

        with connect(self._database_path) as conn:
            filas = conn.execute(
                "SELECT * FROM knowledge_chunks WHERE embedding IS NOT NULL"
            ).fetchall()
        if not filas:
            return []

        # Solo se comparan vectores de la misma dimensión: un cambio de
        # modelo deja vectores viejos incompatibles, y compararlos daría un
        # error de forma o, peor, un número sin sentido.
        compatibles = [f for f in filas if int(f["embedding_dim"] or 0) == consulta.shape[0]]
        descartados = len(filas) - len(compatibles)
        if descartados:
            log.warning(
                "[Vectors] %d fragmentos ignorados: su vector tiene otra dimensión "
                "(cambió el modelo de embeddings, hay que reindexar).",
                descartados,
            )
        if not compatibles:
            return []

        matriz = np.vstack([_unpack(f["embedding"]) for f in compatibles])
        normas = np.linalg.norm(matriz, axis=1)
        normas[normas == 0.0] = 1.0
        puntajes = (matriz @ consulta) / (normas * norma_consulta)

        mejores = np.argsort(puntajes)[::-1][:top_k]
        return [
            (self._chunk_from_row(compatibles[i]), float(puntajes[i]))
            for i in mejores
            if float(puntajes[i]) >= min_score
        ]

    def search_text(self, query: str, top_k: int = 5) -> list[DocumentChunk]:
        """Carril de palabra clave sobre los fragmentos. Sigue funcionando
        sin ningún embedding — es lo que hace que el RAG degrade en vez de
        apagarse."""
        patron = f"%{query.strip()}%"
        with connect(self._database_path) as conn:
            filas = conn.execute(
                "SELECT * FROM knowledge_chunks WHERE text LIKE ? COLLATE NOCASE "
                "ORDER BY chunk_index LIMIT ?",
                (patron, top_k),
            ).fetchall()
        return [self._chunk_from_row(f) for f in filas]

    # --- métricas ------------------------------------------------------

    def count_documents(self) -> int:
        return self._count("SELECT COUNT(*) AS c FROM knowledge_documents")

    def count_chunks(self) -> int:
        return self._count("SELECT COUNT(*) AS c FROM knowledge_chunks")

    def count_embedded(self) -> int:
        return self._count("SELECT COUNT(*) AS c FROM knowledge_chunks WHERE embedding IS NOT NULL")

    def embedding_models(self) -> list[str]:
        with connect(self._database_path) as conn:
            filas = conn.execute(
                "SELECT DISTINCT embedding_model AS m FROM knowledge_chunks "
                "WHERE embedding_model IS NOT NULL"
            ).fetchall()
        return sorted(f["m"] for f in filas)

    def _count(self, sql: str) -> int:
        with connect(self._database_path) as conn:
            return int(conn.execute(sql).fetchone()["c"])

    # --- helpers -------------------------------------------------------

    @staticmethod
    def _chunk_from_row(row: sqlite3.Row) -> DocumentChunk:
        blob = row["embedding"]
        return DocumentChunk(
            chunk_id=row["chunk_id"],
            document_id=row["document_id"],
            index=int(row["chunk_index"]),
            text=row["text"],
            section=row["section"] or "",
            start=int(row["start_offset"] or 0),
            end=int(row["end_offset"] or 0),
            provenance=Provenance.from_dict(json.loads(row["provenance"])),
            metadata=json.loads(row["metadata"]),
            embedding=tuple(float(x) for x in _unpack(blob)) if blob is not None else None,
        )
