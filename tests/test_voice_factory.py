from __future__ import annotations

import pytest

from app.core.config import Settings
from app.voice.factory import create_stt_provider, create_tts_provider
from app.voice.stt import whisper_provider as whisper_module
from app.voice.stt.whisper_provider import WhisperSTTProvider
from app.voice.tts import sapi_provider as sapi_module
from app.voice.tts.edge_provider import EdgeTTSProvider
from app.voice.tts.sapi_provider import SapiTTSProvider


def _settings(**overrides) -> Settings:
    base = dict(
        llm_provider="google",
        model="gemini-flash-lite-latest",
        google_api_key="",
        groq_api_key="",
        openrouter_api_key="",
        anthropic_api_key="",
        openai_api_key="",
        openai_model="gpt-4o-mini",
        nvidia_api_key="",
        nvidia_model="meta/llama-3.3-70b-instruct",
        nvidia_base_url="https://integrate.api.nvidia.com/v1",
        ollama_enabled=False,
        ollama_model="mistral:latest",
        ollama_base_url="http://localhost:11434/v1",
        ai_cost_mode="free_only",
        obsidian_vault_path=None,
        workspace_path=None, documents_allowed_paths=(),
        stt_provider="local",
        tts_provider="local",
        tts_voice="es-MX-JorgeNeural",
        wake_word="jarvis",
        push_to_talk_key="f9",
        stt_model="base",
        stt_language="es",
        confirm_medium_risk=True,
        enable_blocked_tools=False,
        automation_check_interval_seconds=30,
        timezone="UTC", automation_run_on_first_check=False,
        debug=False,
        database_path=None,
        log_dir=None,
        log_level="INFO",
        minimize_to_tray=True,
        global_hotkey="<ctrl>+<alt>+j",
        desktop_ipc_port=48765, start_minimized=False,
    )
    base.update(overrides)
    return Settings(**base)


@pytest.fixture(autouse=True)
def _stub_heavy_backends(monkeypatch):
    # Ni el modelo de Whisper ni el engine de SAPI5 deben tocarse en tests:
    # cargar un modelo real o inicializar el driver de voz de Windows es
    # trabajo pesado que no corresponde a un test unitario del factory.
    monkeypatch.setattr(whisper_module, "WhisperModel", lambda *a, **kw: object())
    monkeypatch.setattr(sapi_module.pyttsx3, "init", lambda: _FakeEngine())


class _FakeEngine:
    def getProperty(self, name):
        return [] if name == "voices" else None

    def setProperty(self, name, value):
        pass

    def stop(self):
        pass


def test_create_stt_provider_dispatches_local():
    provider = create_stt_provider(_settings(stt_provider="local"))
    assert isinstance(provider, WhisperSTTProvider)


def test_create_stt_provider_raises_for_unknown_provider():
    with pytest.raises(ValueError):
        create_stt_provider(_settings(stt_provider="does-not-exist"))


def test_create_tts_provider_dispatches_local():
    provider = create_tts_provider(_settings(tts_provider="local"))
    assert isinstance(provider, SapiTTSProvider)


def test_create_tts_provider_dispatches_edge():
    provider = create_tts_provider(_settings(tts_provider="edge", tts_voice="es-ES-AlvaroNeural"))
    assert isinstance(provider, EdgeTTSProvider)
    assert provider._voice == "es-ES-AlvaroNeural"


def test_create_tts_provider_raises_for_unknown_provider():
    with pytest.raises(ValueError):
        create_tts_provider(_settings(tts_provider="does-not-exist"))
