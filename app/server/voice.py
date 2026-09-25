"""Voz para el navegador (Etapa 2 — Servidor Web).

El navegador graba el audio del micrófono (`MediaRecorder`, webm/opus) y
reproduce la respuesta (`<audio>`), así que este módulo no toca ni el
micrófono local ni el altavoz local — solo hace las dos cosas que el
navegador no puede hacer sin ayuda:

- `transcribe_bytes(data)`: decodifica el audio grabado por el navegador y
  lo transcribe con Whisper local (`faster-whisper`, vía `decode_audio`
  del propio paquete, que soporta ogg/opus/webm sin binarios externos).
- `synthesize(text)`: genera el MP3 de la respuesta con las voces
  neuronales de Edge (`edge-tts`), sin reproducirlo — devuelve los bytes
  para que el navegador los reproduzca.

`WebVoice` es agnóstico del transport (HTTP/WebSocket): recibe bytes y
devuelve texto/bytes. El modelo de Whisper se carga perezosamente (en
background, vía `load()`) para no bloquear el arranque del servidor.
"""

from __future__ import annotations

import asyncio
import tempfile
import uuid
from pathlib import Path
from typing import Any

from app.core.logging_setup import get_logger
from app.voice.tts.edge_provider import DEFAULT_VOICE

log = get_logger("jarvis.server.voice")


class WebVoice:
    def __init__(
        self,
        *,
        model_size: str = "base",
        language: str | None = "es",
        voice: str = DEFAULT_VOICE,
        rate: str = "+0%",
    ) -> None:
        self._model_size = model_size
        self._language = language
        self._voice = voice
        self._rate = rate
        self._model: Any = None  # perezoso: WhisperModel(base) tarda ~10s en cargar

    # --- STT ---------------------------------------------------------------

    async def load(self) -> None:
        """Precarga el modelo de Whisper en background (ver `_ensure_model`).
        Idempotente y tolerante a que falte la dependencia opcional."""
        await asyncio.to_thread(self._ensure_model)

    def _ensure_model(self) -> Any:
        if self._model is None:
            from faster_whisper import WhisperModel

            self._model = WhisperModel(self._model_size, device="cpu", compute_type="int8")
        return self._model

    async def transcribe_bytes(self, data: bytes) -> str:
        if not data:
            return ""
        return await asyncio.to_thread(self._transcribe_bytes_sync, data)

    def _transcribe_bytes_sync(self, data: bytes) -> str:
        """Decodifica el audio del navegador (webm/opus) y lo transcribe.
        `faster_whisper.audio.decode_audio` usa PyAV: soporta los contenedores
        del navegador sin depender de un binario de ffmpeg del sistema."""
        from faster_whisper.audio import decode_audio

        self._ensure_model()
        ruta = Path(tempfile.gettempdir()) / f"jarvis_web_stt_{uuid.uuid4().hex}.webm"
        try:
            ruta.write_bytes(data)
            audio = decode_audio(str(ruta))
        finally:
            ruta.unlink(missing_ok=True)
        if audio.size == 0:
            return ""
        segments, _info = self._model.transcribe(audio, language=self._language)
        texto = "".join(segment.text for segment in segments).strip()
        log.info("STT web: Whisper devolvió texto=%r", texto)
        return texto

    async def transcribe_file(self, path: str) -> str:
        """Transcribe un archivo de audio ya grabado en el servidor (misma
        ruta que `WhisperSTTProvider.transcribe_file`)."""
        return await asyncio.to_thread(self._transcribe_file_sync, path)

    def _transcribe_file_sync(self, path: str) -> str:
        from faster_whisper.audio import decode_audio

        self._ensure_model()
        audio = decode_audio(path)
        if audio.size == 0:
            return ""
        segments, _info = self._model.transcribe(audio, language=self._language)
        return "".join(segment.text for segment in segments).strip()

    # --- TTS ---------------------------------------------------------------

    async def synthesize(self, text: str) -> bytes:
        """Sintetiza `text` a MP3 (bytes) con Edge TTS — sin reproducirlo;
        el navegador lo reproduce con un elemento `<audio>`."""
        text = text.strip()
        if not text:
            return b""
        import edge_tts

        communicator = edge_tts.Communicate(text, self._voice, rate=self._rate)
        chunks: list[bytes] = []
        async for chunk in communicator.stream():
            if chunk["type"] == "audio":
                chunks.append(chunk["data"])
        return b"".join(chunks)