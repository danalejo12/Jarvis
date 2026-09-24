from __future__ import annotations

import asyncio
import threading
from dataclasses import dataclass
from typing import Any


class OCRUnavailableError(Exception):
    """RapidOCR no está instalado o no pudo cargar sus modelos. El mensaje
    dice cómo arreglarlo."""


@dataclass(frozen=True)
class TextLine:
    text: str
    score: float
    # Cuatro esquinas [x, y] en píxeles, en el orden que devuelve RapidOCR.
    box: tuple[tuple[float, float], ...]


class LocalOCR:
    """OCR 100% local sobre RapidOCR (github.com/RapidAI/RapidOCR, Apache-2.0):
    modelos PP-OCR de PaddleOCR exportados a ONNX, corridos con onnxruntime.
    Sin torch, sin binario de Tesseract y sin mandar la imagen a ninguna API.

    El motor tarda unos segundos en cargar los modelos, así que se crea una
    sola vez, en la primera lectura (no al arrancar JARVIS), y se reutiliza.
    """

    def __init__(self, min_score: float = 0.5) -> None:
        self._min_score = min_score
        self._engine: Any = None
        self._lock = threading.Lock()

    async def read(self, image: bytes) -> list[TextLine]:
        return await asyncio.to_thread(self._read_sync, image)

    def _get_engine(self) -> Any:
        with self._lock:
            if self._engine is None:
                try:
                    from rapidocr import RapidOCR
                except ImportError as exc:
                    raise OCRUnavailableError(
                        "Falta RapidOCR para leer texto. Instalalo con: pip install -e \".[vision]\""
                    ) from exc
                try:
                    self._engine = RapidOCR()
                except Exception as exc:  # noqa: BLE001 — falla de modelos/onnxruntime, se reporta
                    raise OCRUnavailableError(f"RapidOCR no pudo cargar sus modelos: {exc}") from exc
            return self._engine

    def _read_sync(self, image: bytes) -> list[TextLine]:
        resultado = self._get_engine()(image)
        # Sin texto detectado, RapidOCR deja txts/scores/boxes en None.
        if resultado.txts is None:
            return []
        lineas = []
        for texto, score, box in zip(resultado.txts, resultado.scores, resultado.boxes):
            if score < self._min_score or not texto.strip():
                continue
            lineas.append(
                TextLine(
                    text=texto,
                    score=float(score),
                    box=tuple((float(x), float(y)) for x, y in box),
                )
            )
        return lineas
