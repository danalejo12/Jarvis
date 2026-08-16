from __future__ import annotations

import asyncio
import io

from PIL import ImageGrab

from app.interfaces.vision_provider import VisionProvider


class ScreenCapture(VisionProvider):
    """Captura la pantalla actual como PNG — 100% local. No hace OCR
    tradicional (no depende de un binario de Tesseract externo): el
    análisis de lo capturado lo hace un modelo de IA con visión a través de
    `ScreenAnalysisTool` (`app/tools/vision.py`), que entiende contexto y
    elementos de UI además de texto, no solo caracteres.
    """

    async def capture_screen(self) -> bytes:
        return await asyncio.to_thread(self._capture_sync)

    @staticmethod
    def _capture_sync() -> bytes:
        imagen = ImageGrab.grab()
        buffer = io.BytesIO()
        imagen.save(buffer, format="PNG")
        return buffer.getvalue()
