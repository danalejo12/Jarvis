from __future__ import annotations

import asyncio
import ctypes
import tempfile
import uuid
from pathlib import Path

import edge_tts

from app.interfaces.tts_provider import TextToSpeechProvider

DEFAULT_VOICE = "es-MX-JorgeNeural"


class EdgeTTSProvider(TextToSpeechProvider):
    """Implementación de TextToSpeechProvider sobre las voces neuronales de
    Microsoft Edge (paquete `edge-tts`): gratis, sin API key, y mucho más
    naturales que las voces SAPI5 de Windows — a cambio de necesitar
    conexión a internet (a diferencia de `SapiTTSProvider`, que es 100%
    local). Reproduce el audio con el Media Control Interface de Windows
    (`winmm`, vía `ctypes`) en vez de agregar una dependencia de
    reproducción de audio nueva.
    """

    def __init__(self, voice: str = DEFAULT_VOICE, rate: str = "+0%") -> None:
        self._voice = voice
        self._rate = rate

    async def speak(self, text: str) -> None:
        text = text.strip()
        if not text:
            return
        ruta = Path(tempfile.gettempdir()) / f"jarvis_tts_{uuid.uuid4().hex}.mp3"
        try:
            await self._synthesize(text, ruta)
            await asyncio.to_thread(self._play, ruta)
        finally:
            ruta.unlink(missing_ok=True)

    async def _synthesize(self, text: str, ruta: Path) -> None:
        communicator = edge_tts.Communicate(text, self._voice, rate=self._rate)
        await communicator.save(str(ruta))

    @staticmethod
    def _play(ruta: Path) -> None:
        # MCI (no pyttsx3/playsound): evita agregar una librería de
        # reproducción de audio solo para reproducir el mp3 que devuelve
        # edge-tts — winmm ya viene con Windows.
        alias = f"jarvis_{uuid.uuid4().hex[:8]}"
        winmm = ctypes.windll.winmm
        winmm.mciSendStringW(f'open "{ruta}" type mpegvideo alias {alias}', None, 0, None)
        try:
            winmm.mciSendStringW(f"play {alias} wait", None, 0, None)
        finally:
            winmm.mciSendStringW(f"close {alias}", None, 0, None)
