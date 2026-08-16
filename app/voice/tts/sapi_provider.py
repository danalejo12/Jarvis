from __future__ import annotations

import asyncio

import pyttsx3

from app.interfaces.tts_provider import TextToSpeechProvider


class SapiTTSProvider(TextToSpeechProvider):
    """Implementación de TextToSpeechProvider sobre Windows SAPI5
    (vía `pyttsx3`), 100% local y sin conexión."""

    def __init__(self, language: str = "es", rate: int | None = None) -> None:
        self._language = language
        self._rate = rate
        self._voice_id = self._find_voice_id(language)

    async def speak(self, text: str) -> None:
        text = text.strip()
        if not text:
            return
        await asyncio.to_thread(self._speak_sync, text)

    def _speak_sync(self, text: str) -> None:
        # Se crea un engine nuevo por llamada: reusar una sola instancia de
        # pyttsx3 entre hilos de `asyncio.to_thread` es propenso a bloqueos
        # con el driver SAPI5 de Windows.
        engine = pyttsx3.init()
        if self._voice_id is not None:
            engine.setProperty("voice", self._voice_id)
        if self._rate is not None:
            engine.setProperty("rate", self._rate)
        engine.say(text)
        engine.runAndWait()
        engine.stop()

    @staticmethod
    def _find_voice_id(language: str) -> str | None:
        engine = pyttsx3.init()
        try:
            for voice in engine.getProperty("voices"):
                languages = [str(lang).lower() for lang in (voice.languages or [])]
                if any(language.lower() in lang for lang in languages) or language.lower() in voice.id.lower():
                    return voice.id
            return None
        finally:
            engine.stop()
