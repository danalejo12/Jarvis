"""Modelos de documento y fragmento (chunk).

Un `SourceDocument` es lo que entró al sistema (un PDF, un `.md`, un archivo
de código, una página web). Un `DocumentChunk` es el pedazo que realmente se
embebe y se recupera: el LLM nunca recibe el documento entero, recibe los
fragmentos relevantes con su cita.

La separación importa porque la unidad de *procedencia* y la unidad de
*recuperación* son distintas. El usuario pregunta "¿de dónde sacaste eso?" y
la respuesta útil no es "de arquitectura.pdf" sino "de arquitectura.pdf,
sección 3.2, líneas 40-58" — que es exactamente lo que guarda un chunk.
"""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.knowledge.schema import Provenance, SourceType


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _new_id() -> str:
    return uuid.uuid4().hex


def content_fingerprint(text: str) -> str:
    """SHA-256 del contenido normalizado.

    Es la clave de idempotencia de la ingestión: reingerir un archivo que no
    cambió no debe duplicar nada ni recalcular embeddings (que es la parte
    cara). También detecta que un archivo *sí* cambió aunque su nombre y su
    fecha digan lo contrario."""
    return hashlib.sha256(" ".join(text.split()).encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class SourceDocument:
    """Un documento ya parseado, antes de fragmentarse.

    `sections` conserva la estructura que el parser pudo detectar (títulos de
    Markdown, hojas de un XLSX, funciones de un archivo de código). El
    chunker la usa para cortar por límites con sentido en vez de a ciegas
    cada N caracteres."""

    title: str
    text: str
    provenance: Provenance
    document_id: str = field(default_factory=_new_id)
    media_type: str = "text/plain"
    sections: tuple["DocumentSection", ...] = ()
    metadata: dict[str, Any] = field(default_factory=dict)
    ingested_at: datetime = field(default_factory=_now)

    def __post_init__(self) -> None:
        if not self.title.strip():
            raise ValueError("SourceDocument.title no puede estar vacío.")

    @property
    def fingerprint(self) -> str:
        return content_fingerprint(self.text)

    @property
    def is_empty(self) -> bool:
        return not self.text.strip()

    def to_dict(self) -> dict[str, Any]:
        return {
            "document_id": self.document_id,
            "title": self.title,
            "media_type": self.media_type,
            "provenance": self.provenance.to_dict(),
            "metadata": self.metadata,
            "fingerprint": self.fingerprint,
            "ingested_at": self.ingested_at.isoformat(),
        }


@dataclass(frozen=True)
class DocumentSection:
    """Un tramo estructural del documento: un encabezado y su cuerpo.

    `level` es la profundidad (1 = `# título`, 2 = `## subtítulo`); `start`
    es el offset en caracteres dentro del texto completo, que es lo que
    permite decir después *dónde* estaba un fragmento."""

    title: str
    body: str
    level: int = 1
    start: int = 0

    @property
    def label(self) -> str:
        return self.title.strip() or "(sin título)"


@dataclass(frozen=True)
class DocumentChunk:
    """Un fragmento recuperable, con su cita ya resuelta.

    `embedding` es `None` hasta que un `EmbeddingProvider` real lo calcule.
    Nunca se rellena con ceros: un vector inventado no falla ruidosamente,
    contamina en silencio todos los resultados de similitud."""

    document_id: str
    text: str
    index: int
    provenance: Provenance
    chunk_id: str = field(default_factory=_new_id)
    section: str = ""
    start: int = 0
    end: int = 0
    embedding: tuple[float, ...] | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.text.strip():
            raise ValueError("DocumentChunk.text no puede estar vacío.")
        if self.index < 0:
            raise ValueError("DocumentChunk.index no puede ser negativo.")

    @property
    def fingerprint(self) -> str:
        return content_fingerprint(self.text)

    @property
    def has_embedding(self) -> bool:
        return self.embedding is not None

    def locator(self) -> str:
        """Dónde estaba este fragmento, en formato legible para una cita."""
        base = self.provenance.label or self.provenance.locator
        if self.section:
            return f"{base} › {self.section}"
        return f"{base} (fragmento {self.index + 1})"

    def preview(self, max_chars: int = 240) -> str:
        limpio = " ".join(self.text.split())
        return limpio if len(limpio) <= max_chars else f"{limpio[:max_chars].rstrip()}…"

    def with_embedding(self, embedding: tuple[float, ...]) -> DocumentChunk:
        from dataclasses import replace

        return replace(self, embedding=embedding)


def provenance_for_path(path: Path, source_type: SourceType | None = None) -> Provenance:
    """Procedencia de un archivo local.

    El tipo se infiere de la extensión cuando no se pasa explícitamente:
    el código fuente es `CODE` (más confiable: es la verdad ejecutable del
    sistema) y el resto `DOCUMENT`."""
    if source_type is None:
        source_type = (
            SourceType.CODE
            if path.suffix.lower() in {".py", ".js", ".ts", ".java", ".go", ".rs", ".c", ".cpp", ".cs"}
            else SourceType.DOCUMENT
        )
    return Provenance(type=source_type, locator=str(path), label=path.name)
