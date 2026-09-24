"""Fragmentación de documentos.

El chunking es la decisión más subestimada de un RAG. Cortar cada N
caracteres a ciegas parte oraciones al medio, separa una afirmación de su
sujeto y produce fragmentos que embeben mal: el vector de "…por lo tanto se
eligió SQLite porque" no se parece a nada que alguien vaya a preguntar.

Reglas de este chunker, en orden de prioridad:

1. **Nunca cruzar una sección.** Si el parser detectó estructura (títulos de
   Markdown, páginas de un PDF, hojas de un XLSX, funciones de un archivo de
   código), cada fragmento pertenece a exactamente una — así la cita puede
   decir "arquitectura.md › 3. Seguridad".
2. **Cortar en el límite más fuerte disponible**: párrafo > oración >
   palabra. Un corte a mitad de palabra no ocurre nunca.
3. **Solapamiento entre fragmentos contiguos**, para que una idea que cae
   justo en el borde aparezca completa en al menos uno de los dos.
4. **No emitir fragmentos insignificantes**: una cola de 15 caracteres se
   pega al fragmento anterior en vez de convertirse en ruido recuperable.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.core.logging_setup import get_logger
from app.knowledge.documents import DocumentChunk, SourceDocument

log = get_logger("chunking")

DEFAULT_MAX_CHARS = 1200
DEFAULT_OVERLAP_CHARS = 150
DEFAULT_MIN_CHARS = 80

_PARAGRAPH = re.compile(r"\n\s*\n")
# Fin de oración: puntuación de cierre seguida de espacio. Incluye los signos
# de apertura del español porque un texto en castellano los usa y cortar
# antes de un "¿" deja la pregunta huérfana del párrafo anterior.
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-ZÁÉÍÓÚÑ¿¡])")


@dataclass(frozen=True)
class ChunkingConfig:
    max_chars: int = DEFAULT_MAX_CHARS
    overlap_chars: int = DEFAULT_OVERLAP_CHARS
    min_chars: int = DEFAULT_MIN_CHARS

    def __post_init__(self) -> None:
        if self.max_chars <= 0:
            raise ValueError("max_chars debe ser mayor que cero.")
        if self.overlap_chars < 0:
            raise ValueError("overlap_chars no puede ser negativo.")
        if self.overlap_chars >= self.max_chars:
            # Con solapamiento >= tamaño, cada fragmento repetiría entero al
            # anterior y el avance sería cero: bucle infinito garantizado.
            raise ValueError("overlap_chars debe ser menor que max_chars.")
        if self.min_chars < 0:
            raise ValueError("min_chars no puede ser negativo.")


class Chunker:
    """Convierte un `SourceDocument` en fragmentos recuperables."""

    def __init__(self, config: ChunkingConfig | None = None) -> None:
        self._config = config or ChunkingConfig()

    @property
    def config(self) -> ChunkingConfig:
        return self._config

    def chunk(self, document: SourceDocument) -> list[DocumentChunk]:
        """Fragmenta el documento. Lista vacía si no hay nada indexable."""
        if document.is_empty:
            return []

        if document.sections:
            piezas = [
                (seccion.label, texto)
                for seccion in document.sections
                for texto in self._split(self._section_text(seccion))
            ]
        else:
            piezas = [("", texto) for texto in self._split(document.text)]

        fragmentos: list[DocumentChunk] = []
        cursor = 0
        for indice, (seccion, texto) in enumerate(piezas):
            # El offset se busca desde donde quedó el anterior: así dos
            # fragmentos con texto idéntico (frecuente en tablas y logs) no
            # reportan los dos la misma posición.
            inicio = document.text.find(texto[:60], cursor)
            if inicio < 0:
                inicio = cursor
            fin = inicio + len(texto)
            cursor = max(cursor, inicio + 1)

            fragmentos.append(
                DocumentChunk(
                    document_id=document.document_id,
                    text=texto,
                    index=indice,
                    provenance=document.provenance,
                    section=seccion,
                    start=inicio,
                    end=fin,
                    metadata={"media_type": document.media_type},
                )
            )

        log.debug("[Chunking] '%s' -> %d fragmentos", document.title, len(fragmentos))
        return fragmentos

    # --- internos ------------------------------------------------------

    @staticmethod
    def _section_text(seccion) -> str:
        """Texto de una sección con su título al frente.

        El título se incluye a propósito: "Seguridad" dentro del fragmento
        hace que el embedding capture de qué trata, aunque el cuerpo nunca
        repita la palabra."""
        cuerpo = seccion.body.strip()
        titulo = seccion.title.strip()
        if not cuerpo:
            return titulo
        if not titulo or cuerpo.startswith(titulo):
            return cuerpo
        return f"{titulo}\n\n{cuerpo}"

    def _split(self, texto: str) -> list[str]:
        texto = texto.strip()
        if not texto:
            return []
        if len(texto) <= self._config.max_chars:
            return [texto]

        unidades = self._atomic_units(texto)
        fragmentos: list[str] = []
        actual = ""

        for unidad in unidades:
            if not actual:
                actual = unidad
                continue
            candidato = f"{actual}\n\n{unidad}" if "\n" in actual or len(unidad) > 80 else f"{actual} {unidad}"
            if len(candidato) <= self._config.max_chars:
                actual = candidato
            else:
                fragmentos.append(actual)
                actual = self._with_overlap(actual, unidad)

        if actual:
            fragmentos.append(actual)

        return self._merge_tails(fragmentos)

    def _atomic_units(self, texto: str) -> list[str]:
        """Unidades que nunca se parten si se puede evitar: párrafos; los
        párrafos largos se bajan a oraciones; una oración más larga que el
        máximo se corta por palabras (último recurso, nunca a mitad de
        palabra)."""
        unidades: list[str] = []
        for parrafo in (p.strip() for p in _PARAGRAPH.split(texto)):
            if not parrafo:
                continue
            if len(parrafo) <= self._config.max_chars:
                unidades.append(parrafo)
                continue
            # Nunca sale una oración vacía: `parrafo` ya viene recortado y el
            # corte exige puntuación antes y mayúscula después.
            for oracion in (o.strip() for o in _SENTENCE_END.split(parrafo)):
                if len(oracion) <= self._config.max_chars:
                    unidades.append(oracion)
                else:
                    unidades.extend(self._split_by_words(oracion))
        return unidades

    def _split_by_words(self, texto: str) -> list[str]:
        piezas: list[str] = []
        actual: list[str] = []
        largo = 0
        for palabra in texto.split():
            extra = len(palabra) + (1 if actual else 0)
            if largo + extra > self._config.max_chars and actual:
                piezas.append(" ".join(actual))
                actual, largo = [], 0
                extra = len(palabra)
            actual.append(palabra)
            largo += extra
        if actual:
            piezas.append(" ".join(actual))
        return piezas

    def _with_overlap(self, anterior: str, siguiente: str) -> str:
        """Arranca el fragmento nuevo repitiendo la cola del anterior.

        La cola se recorta al espacio más cercano para no empezar a mitad de
        palabra. Si el solapamiento no entra junto al contenido nuevo, se
        omite: perder contexto es preferible a violar `max_chars`."""
        if self._config.overlap_chars == 0:
            return siguiente

        cola = anterior[-self._config.overlap_chars:]
        corte = cola.find(" ")
        if corte > 0:
            cola = cola[corte + 1:]
        cola = cola.strip()

        if not cola or len(cola) + len(siguiente) + 1 > self._config.max_chars:
            return siguiente
        return f"{cola} {siguiente}"

    def _merge_tails(self, fragmentos: list[str]) -> list[str]:
        """Pega al anterior cualquier fragmento demasiado corto para valer
        como resultado por sí mismo."""
        if len(fragmentos) < 2:
            return fragmentos

        resultado: list[str] = [fragmentos[0]]
        for fragmento in fragmentos[1:]:
            anterior = resultado[-1]
            if (
                len(fragmento) < self._config.min_chars
                and len(anterior) + len(fragmento) + 1 <= self._config.max_chars
            ):
                resultado[-1] = f"{anterior} {fragmento}"
            else:
                resultado.append(fragmento)
        return resultado
