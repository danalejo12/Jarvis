from __future__ import annotations

import pytest

from app.ai.routing.health import HealthStatus
from app.core.config import Settings
from app.ui import provider_status as provider_status_module
from app.ui.provider_status import ALL_PROVIDER_IDS, build_provider_status


def _settings(**overrides) -> Settings:
    base = dict(
        llm_provider="google",
        model="gemini-flash-lite-latest",
        google_api_key="g",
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


class _FakeRouter:
    def __init__(self, statuses: dict[str, HealthStatus]) -> None:
        self._statuses = statuses

    def status_report(self) -> dict[str, HealthStatus]:
        return self._statuses


def _row(filas: list[dict], provider_id: str) -> dict:
    return next(f for f in filas if f["id"] == provider_id)


def test_all_provider_ids_covers_every_row():
    settings = _settings()
    filas = build_provider_status(settings, router=None)

    assert {f["id"] for f in filas} == set(ALL_PROVIDER_IDS)


def test_unconfigured_provider_shows_not_configured():
    settings = _settings(google_api_key="g", groq_api_key="", anthropic_api_key="")
    filas = build_provider_status(settings, router=None)

    fila = _row(filas, "anthropic")
    assert fila["status"] == HealthStatus.NOT_CONFIGURED.value
    assert "NO CONFIGURADO" in fila["text"]


def test_configured_provider_without_router_shows_unknown():
    settings = _settings(google_api_key="g")
    filas = build_provider_status(settings, router=None)

    fila = _row(filas, "google")
    assert fila["status"] == HealthStatus.UNKNOWN.value
    assert "SIN PROBAR" in fila["text"]


def test_configured_provider_reflects_real_router_status():
    settings = _settings(google_api_key="g")
    router = _FakeRouter({"google": HealthStatus.AVAILABLE})
    filas = build_provider_status(settings, router)

    fila = _row(filas, "google")
    assert fila["status"] == HealthStatus.AVAILABLE.value
    assert "CONECTADO" in fila["text"]


def test_nvidia_configured_but_never_called_shows_pending_validation():
    settings = _settings(google_api_key="g", nvidia_api_key="n")
    router = _FakeRouter({"google": HealthStatus.AVAILABLE})  # nvidia ausente = UNKNOWN
    filas = build_provider_status(settings, router)

    fila = _row(filas, "nvidia")
    assert fila["status"] == HealthStatus.PENDING_VALIDATION.value
    assert "PENDIENTE DE VALIDACIÓN" in fila["text"]


def test_nvidia_with_real_status_does_not_show_pending():
    settings = _settings(google_api_key="g", nvidia_api_key="n")
    router = _FakeRouter({"nvidia": HealthStatus.RATE_LIMITED})
    filas = build_provider_status(settings, router)

    fila = _row(filas, "nvidia")
    assert fila["status"] == HealthStatus.RATE_LIMITED.value


def test_ollama_never_probed_when_router_status_already_known(monkeypatch):
    called = []
    monkeypatch.setattr(
        provider_status_module.urllib.request, "urlopen", lambda *a, **k: called.append(1)
    )
    settings = _settings(google_api_key="g", ollama_enabled=True)
    router = _FakeRouter({"ollama": HealthStatus.AVAILABLE})

    filas = build_provider_status(settings, router)

    fila = _row(filas, "ollama")
    assert fila["status"] == HealthStatus.AVAILABLE.value
    assert called == []  # no debe probar si ya hay un estado real


def test_ollama_probed_online_when_status_unknown(monkeypatch):
    monkeypatch.setattr(provider_status_module.urllib.request, "urlopen", lambda *a, **k: object())
    settings = _settings(google_api_key="g", ollama_enabled=True)

    filas = build_provider_status(settings, router=None)

    fila = _row(filas, "ollama")
    assert "EN LÍNEA" in fila["text"]


def test_ollama_probed_offline_when_status_unknown(monkeypatch):
    def _raise(*a, **k):
        raise OSError("connection refused")

    monkeypatch.setattr(provider_status_module.urllib.request, "urlopen", _raise)
    settings = _settings(google_api_key="g", ollama_enabled=True)

    filas = build_provider_status(settings, router=None)

    fila = _row(filas, "ollama")
    assert "SIN CONEXIÓN" in fila["text"]


def test_never_exposes_api_keys(monkeypatch):
    monkeypatch.setattr(provider_status_module.urllib.request, "urlopen", lambda *a, **k: object())
    settings = _settings(google_api_key="secreto-super-privado", ollama_enabled=True)
    filas = build_provider_status(settings, router=None)

    for fila in filas:
        assert "secreto-super-privado" not in str(fila)
