from __future__ import annotations

import asyncio
import ctypes
import tempfile
import threading
import time
import uuid
from pathlib import Path
from typing import ClassVar
from typing import Callable

import edge_tts

from app.interfaces.tts_provider import TextToSpeechProvider

DEFAULT_VOICE = "es-MX-JorgeNeural"

# edge-tts reporta offset/duration en "ticks" de 100ns (la unidad clásica de
# SAPI/Azure Speech, 10_000_000 ticks = 1 segundo) — verificado en vivo
# contra el paquete instalado: la primera palabra de una frase de prueba
# llegó con offset=1000000, es decir 0.1s. Dividir por esta constante
# convierte a segundos.
_TICKS_PER_SECOND = 10_000_000


class EdgeTTSProvider(TextToSpeechProvider):
    """Implementación de TextToSpeechProvider sobre las voces neuronales de
    Microsoft Edge (paquete `edge-tts`): gratis, sin API key, y mucho más
    naturales que las voces SAPI5 de Windows — a cambio de necesitar
    conexión a internet (a diferencia de `SapiTTSProvider`, que es 100%
    local). Reproduce el audio con el Media Control Interface de Windows
    (`winmm`, vía `ctypes`) en vez de agregar una dependencia de
    reproducción de audio nueva.

    Fase 12 Definitiva (Desktop): si se pasa `on_word`, la síntesis pide a
    edge-tts sus eventos reales de límite de palabra (`WordBoundary`) y los
    reproduce contra el reloj de pared mientras el audio suena — un pulso
    por palabra sincronizado con el habla real, no una animación aleatoria.
    No es análisis de amplitud del audio (eso requeriría decodificar el mp3,
    una dependencia nueva y un punto de fragilidad extra); es la reproducción
    del cronograma de palabras que el propio servicio ya informa.
    """

    # Audios MCI abiertos por `_play`. A nivel de clase porque `_play` es
    # estático (así lo usan los tests y los hilos de `to_thread`): antes el
    # alias quedaba en una variable local, `stop()` nunca lo veía y el botón
    # de parar no cortaba la voz de Edge. JARVIS reproduce una sola voz a la
    # vez, así que parar "los activos" es parar el actual.
    _active_aliases: ClassVar[set[str]] = set()
    _aliases_lock: ClassVar[threading.Lock] = threading.Lock()

    def __init__(self, voice: str = DEFAULT_VOICE, rate: str = "+0%") -> None:
        self._voice = voice
        self._rate = rate
        self._stop_event = threading.Event()

    async def speak(self, text: str, on_word: Callable[[str], None] | None = None) -> None:
        text = text.strip()
        if not text:
            return
        self._stop_event.clear()
        ruta = Path(tempfile.gettempdir()) / f"jarvis_tts_{uuid.uuid4().hex}.mp3"
        try:
            boundaries = await self._synthesize(text, ruta)
            await asyncio.to_thread(self._play, ruta, boundaries, on_word)
        finally:
            ruta.unlink(missing_ok=True)

    async def stop(self) -> None:
        """Detiene la reproducción actual. Usa MCI `stop` + `close` para
        cortar el audio inmediatamente, y senala el evento de stop para
        que el loop de on_word también se detenga."""
        self._stop_event.set()
        with self._aliases_lock:
            aliases = sorted(self._active_aliases)
            self._active_aliases.clear()
        for alias in aliases:
            try:
                winmm = ctypes.windll.winmm
                winmm.mciSendStringW(f"stop {alias}", None, 0, None)
                winmm.mciSendStringW(f"close {alias}", None, 0, None)
            except Exception:
                pass

    async def _synthesize(self, text: str, ruta: Path) -> list[tuple[float, float, str]]:
        # boundary="WordBoundary" es obligatorio pasarlo explícito: el
        # default de la librería es "SentenceBoundary", que no sirve para
        # pulsar por palabra (verificado en vivo).
        communicator = edge_tts.Communicate(text, self._voice, rate=self._rate, boundary="WordBoundary")
        chunks: list[bytes] = []
        boundaries: list[tuple[float, float, str]] = []
        async for chunk in communicator.stream():
            if chunk["type"] == "audio":
                chunks.append(chunk["data"])
            elif chunk["type"] == "WordBoundary":
                boundaries.append(
                    (
                        chunk["offset"] / _TICKS_PER_SECOND,
                        chunk["duration"] / _TICKS_PER_SECOND,
                        chunk.get("text", ""),
                    )
                )
        ruta.write_bytes(b"".join(chunks))
        return boundaries

    @staticmethod
    def _play(
        ruta: Path,
        boundaries: list[tuple[float, float, str]] | None = None,
        on_word: Callable[[str], None] | None = None,
    ) -> None:
        # MCI (no pyttsx3/playsound): evita agregar una librería de
        # reproducción de audio solo para reproducir el mp3 que devuelve
        # edge-tts — winmm ya viene con Windows.
        alias = f"jarvis_{uuid.uuid4().hex[:8]}"
        winmm = ctypes.windll.winmm
        winmm.mciSendStringW(f'open "{ruta}" type mpegvideo alias {alias}', None, 0, None)
        with EdgeTTSProvider._aliases_lock:
            EdgeTTSProvider._active_aliases.add(alias)
        try:
            if not boundaries or on_word is None:
                winmm.mciSendStringW(f"play {alias} wait", None, 0, None)
                return

            # Reproducción sin "wait": no bloquea, para poder ir emitiendo
            # on_word() en sincronía con el cronograma real reportado por
            # edge-tts, medido contra el reloj de pared desde este instante.
            start = time.monotonic()
            winmm.mciSendStringW(f"play {alias}", None, 0, None)
            for offset, _duration, word in boundaries:
                if alias not in EdgeTTSProvider._active_aliases:
                    return  # stop(): no seguir animando palabras de un audio cortado
                delay = (start + offset) - time.monotonic()
                if delay > 0:
                    time.sleep(delay)
                on_word(word)
            last_offset, last_duration, _ = boundaries[-1]
            # `last_duration` es solo la duración nominal de la ÚLTIMA
            # palabra según edge-tts — no incluye la cola real de audio
            # (decaimiento de la pronunciación, pausa de cierre de frase),
            # así que cerrar el dispositivo apenas se cumple ese tiempo
            # corta el final de la oración (verificado en vivo). Colchón
            # fijo para dejar terminar el audio real antes de `close`.
            _TRAILING_PAD_SECONDS = 0.4
            remaining = (start + last_offset + last_duration + _TRAILING_PAD_SECONDS) - time.monotonic()
            if remaining > 0:
                time.sleep(remaining)
        finally:
            with EdgeTTSProvider._aliases_lock:
                EdgeTTSProvider._active_aliases.discard(alias)
            winmm.mciSendStringW(f"close {alias}", None, 0, None)
