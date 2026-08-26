from __future__ import annotations

import asyncio

import numpy as np
from faster_whisper import WhisperModel

from app.core.logging_setup import get_logger
from app.interfaces.stt_provider import SpeechToTextProvider
from app.voice.push_to_talk import PushToTalkRecorder

log = get_logger("jarvis.voice.stt")


class WhisperSTTProvider(SpeechToTextProvider):
    """Implementación de SpeechToTextProvider con Whisper local
    (`faster-whisper`, corre 100% en CPU/GPU local, sin conexión tras
    descargar el modelo la primera vez) y activación por push-to-talk."""

    def __init__(
        self,
        recorder: PushToTalkRecorder,
        model_size: str = "base",
        language: str | None = "es",
    ) -> None:
        # Público: callers con necesidades más finas (ej. la UI gráfica, que
        # quiere distinguir "esperando la tecla" de "grabando") pueden pilotar
        # `recorder` directamente en vez de pasar por `listen()`.
        self.recorder = recorder
        self._language = language
        self._model = WhisperModel(model_size, device="cpu", compute_type="int8")

    async def listen(self) -> str:
        audio = await asyncio.to_thread(self.recorder.record)
        if audio.size == 0:
            return ""
        return await self.transcribe(audio)

    async def transcribe(self, audio: np.ndarray) -> str:
        if audio.size == 0:
            return ""
        return await asyncio.to_thread(self._transcribe_sync, audio)

    async def transcribe_file(self, path: str) -> str:
        """Transcribe un archivo de audio ya grabado (ej. una nota de voz de
        Telegram, `TelegramInterface.handle_voice`) en vez de grabar del
        micrófono local. Decodifica con PyAV vía
        `faster_whisper.audio.decode_audio` — soporta ogg/opus, mp3, wav,
        lo que sea, sin depender de un binario de ffmpeg del sistema."""
        return await asyncio.to_thread(self._transcribe_file_sync, path)

    def _transcribe_file_sync(self, path: str) -> str:
        from faster_whisper.audio import decode_audio

        audio = decode_audio(path)
        return self._transcribe_sync(audio)

    def _transcribe_sync(self, audio: np.ndarray) -> str:
        duration_s = audio.size / 16000
        log.info("STT: recibidos %d samples (%.2fs) para transcribir", audio.size, duration_s)
        segments, _info = self._model.transcribe(audio, language=self._language)
        text = "".join(segment.text for segment in segments).strip()
        log.info("STT: Whisper devolvió texto=%r", text)
        return text
