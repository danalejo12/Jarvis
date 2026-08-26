from __future__ import annotations

from app.core.config import Settings
from app.interfaces.stt_provider import SpeechToTextProvider
from app.interfaces.tts_provider import TextToSpeechProvider


def create_stt_provider(settings: Settings) -> SpeechToTextProvider:
    """Instancia el SpeechToTextProvider seleccionado vía `Settings.stt_provider`."""
    if settings.stt_provider == "local":
        from app.voice.push_to_talk import PushToTalkRecorder
        from app.voice.stt.whisper_provider import WhisperSTTProvider

        recorder = PushToTalkRecorder(hotkey=settings.push_to_talk_key)
        return WhisperSTTProvider(
            recorder=recorder, model_size=settings.stt_model, language=settings.stt_language
        )
    raise ValueError(f"Proveedor STT desconocido: '{settings.stt_provider}'")


def create_tts_provider(settings: Settings) -> TextToSpeechProvider:
    """Instancia el TextToSpeechProvider seleccionado vía `Settings.tts_provider`."""
    if settings.tts_provider == "local":
        from app.voice.tts.sapi_provider import SapiTTSProvider
        return SapiTTSProvider(language=settings.stt_language)
    if settings.tts_provider == "edge":
        from app.voice.tts.edge_provider import EdgeTTSProvider
        return EdgeTTSProvider(voice=settings.tts_voice)
    raise ValueError(f"Proveedor TTS desconocido: '{settings.tts_provider}'")
