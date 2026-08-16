from __future__ import annotations

from typing import Any

import pytest

from app.voice.tts import sapi_provider as provider_module
from app.voice.tts.sapi_provider import SapiTTSProvider


class _FakeVoice:
    def __init__(self, id_: str, languages: list[str]) -> None:
        self.id = id_
        self.languages = languages


class _FakeEngine:
    def __init__(self, voices: list[_FakeVoice]) -> None:
        self._voices = voices
        self._props: dict[str, Any] = {}
        self.said: list[str] = []
        self.stopped = False

    def getProperty(self, name: str) -> Any:
        if name == "voices":
            return self._voices
        return self._props.get(name)

    def setProperty(self, name: str, value: Any) -> None:
        self._props[name] = value

    def say(self, text: str) -> None:
        self.said.append(text)

    def runAndWait(self) -> None:
        pass

    def stop(self) -> None:
        self.stopped = True


_VOICES = [
    _FakeVoice(r"HKEY...TTS_MS_ES-ES_HELENA_11.0", ["es-ES"]),
    _FakeVoice(r"HKEY...TTS_MS_EN-US_ZIRA_11.0", ["en-US"]),
]


@pytest.fixture
def patch_pyttsx3(monkeypatch):
    engines: list[_FakeEngine] = []

    def _init() -> _FakeEngine:
        engine = _FakeEngine(_VOICES)
        engines.append(engine)
        return engine

    monkeypatch.setattr(provider_module.pyttsx3, "init", _init)
    return engines


def test_selects_voice_matching_language(patch_pyttsx3):
    provider = SapiTTSProvider(language="es")

    assert provider._voice_id == _VOICES[0].id


def test_falls_back_to_none_when_language_not_available(patch_pyttsx3):
    provider = SapiTTSProvider(language="fr")

    assert provider._voice_id is None


async def test_speak_calls_engine_say_and_run(patch_pyttsx3):
    provider = SapiTTSProvider(language="es")

    await provider.speak("Hola, JARVIS.")

    speak_engine = patch_pyttsx3[-1]
    assert speak_engine.said == ["Hola, JARVIS."]
    assert speak_engine.stopped is True
    assert speak_engine.getProperty("voice") == _VOICES[0].id


async def test_speak_with_empty_text_does_nothing(patch_pyttsx3):
    provider = SapiTTSProvider(language="es")
    engines_before = len(patch_pyttsx3)

    await provider.speak("   ")

    assert len(patch_pyttsx3) == engines_before
