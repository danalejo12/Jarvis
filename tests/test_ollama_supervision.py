"""Fase 1: 'el servidor responde' y 'el modelo genera' son estados distintos."""
from __future__ import annotations

import io
import json
import urllib.error
from unittest.mock import Mock

import pytest

from app.core import local_model_health as health
from app.core import local_service_supervisor as supervisor
from app.core.local_service_supervisor import OllamaService


class _World:
    """Entorno controlable: binario, instalador, servidor y generación."""

    def __init__(self, tmp_path):
        self.binary = True
        self.updating = False
        self.server = True
        self.result: str | None = None
        self.loaded = False
        self.probes = 0
        self.children: list[Mock] = []
        self.spawn = Mock(side_effect=self._spawn)
        self.path = tmp_path / "health.json"
        self.service = OllamaService(
            ["ollama.exe", "serve"], "http://127.0.0.1:1/api/tags", tmp_path,
            model="qwen3:0.6b", health_path=self.path,
            probe=lambda _: self.server, spawn=self.spawn,
            binary_present=lambda: self.binary, updating=lambda: self.updating,
            generation_probe=self._generate, model_loaded=lambda: self.loaded,
            run_async=lambda job: job(),
        )

    def _spawn(self, *args, **kwargs):
        child = Mock(pid=len(self.children) + 1)
        child.poll.return_value = None
        self.children.append(child)
        return child

    def _generate(self):
        self.probes += 1
        return self.result

    @property
    def state(self):
        return health.read_health(self.path)


@pytest.fixture
def world(tmp_path):
    return _World(tmp_path)


def test_missing_binary_never_launches_and_backs_off(world, monkeypatch):
    error = Mock()
    monkeypatch.setattr(supervisor.log, "error", error)
    world.binary, world.server = False, False
    for now in range(0, 601, 5):
        world.service.check(now)
    world.spawn.assert_not_called()
    assert world.state["reason"] == health.MISSING_BINARY
    # 15+30+60+120+240 s: pocos avisos, no uno cada 5 segundos.
    assert 3 <= error.call_count <= 7


def test_launches_when_binary_comes_back(world):
    world.binary, world.server = False, False
    world.service.check(0)
    world.binary = True
    world.service.check(400)
    assert world.spawn.call_count == 1


def test_never_launches_while_the_installer_is_running(world):
    world.server, world.updating = False, True
    for now in (0, 5, 100, 1000):
        world.service.check(now)
    world.spawn.assert_not_called()
    assert world.state["reason"] == health.UPDATING


def test_healthy_tags_with_failed_generation_is_degraded(world):
    world.result = health.GENERATION_FAILED
    world.service.check(0)
    assert world.state["state"] == "degraded"
    assert world.state["reason"] == health.GENERATION_FAILED
    world.spawn.assert_not_called()


def test_generation_probe_is_infrequent_and_skipped_when_model_is_loaded(world):
    for now in range(0, 1700, 5):
        world.service.check(now)
    assert world.probes == 1
    world.loaded = True
    for now in range(1700, 3700, 5):
        world.service.check(now)
    assert world.probes == 1
    assert world.state["state"] == "ok"


def test_recovers_after_failure(world):
    world.result = health.TIMEOUT
    world.service.check(0)
    assert world.state["reason"] == health.TIMEOUT
    world.result = None
    world.service.check(3000)
    assert world.state["state"] == "ok"


def test_own_server_restarts_once_when_binary_reappears(world):
    world.server = False
    world.service.check(0)
    world.server, world.binary = True, False
    world.service.check(5)
    child = world.children[0]
    child.terminate.side_effect = lambda: setattr(child.poll, "return_value", 1)
    world.binary = True
    world.service.check(10)
    child.terminate.assert_called_once()
    world.server = False
    world.service.check(15)
    assert world.spawn.call_count == 2
    world.server = True
    world.service.check(20)
    assert child.terminate.call_count == 1
    assert world.state["state"] == "ok"


def test_a_slow_check_does_not_trigger_another_generation(world):
    world.server = False
    world.service.check(0)
    world.server = True
    world.service.check(5)
    assert (world.probes, world.state["state"]) == (1, "ok")
    world.server = False
    world.service.check(10)
    world.server = True
    world.service.check(15)
    assert (world.probes, world.state["state"]) == (1, "ok")
    world.server = False
    for now in range(20, 80, 5):
        world.service.check(now)
    assert world.state["state"] == "starting"


def test_foreign_server_is_never_terminated(world):
    world.binary = False
    world.service.check(0)
    world.binary = True
    world.service.check(400)
    assert world.children == []
    assert world.state["state"] == "ok"


@pytest.mark.parametrize("raised, expected", [
    (urllib.error.HTTPError("u", 404, "x", {}, io.BytesIO(b'{"error":"model not found"}')), health.MODEL_MISSING),
    (urllib.error.HTTPError("u", 500, "x", {}, io.BytesIO(
        b'{"error":"error starting llama-server: llama-server binary not found"}')), health.MISSING_BINARY),
    (urllib.error.HTTPError("u", 500, "x", {}, io.BytesIO(b"boom")), health.GENERATION_FAILED),
    (TimeoutError(), health.TIMEOUT),
    (urllib.error.URLError(TimeoutError()), health.TIMEOUT),
    (urllib.error.URLError(ConnectionRefusedError()), health.SERVER_DOWN),
])
def test_probe_classifies_failures(monkeypatch, raised, expected):
    monkeypatch.setattr(supervisor, "_open_local", Mock(side_effect=raised))
    assert supervisor.probe_generation("m") == expected


@pytest.mark.parametrize("body, expected", [
    ({"done": True, "eval_count": 1}, None),
    ({"done": True, "eval_count": 0}, health.GENERATION_FAILED),
    ({"error": "x"}, health.GENERATION_FAILED),
])
def test_probe_requires_a_real_token(monkeypatch, body, expected):
    monkeypatch.setattr(supervisor, "_open_local", lambda *a, **k: io.BytesIO(json.dumps(body).encode()))
    assert supervisor.probe_generation("m") == expected


def test_stale_or_corrupt_health_is_unknown_not_ok(tmp_path):
    path = tmp_path / "h.json"
    assert health.read_health(path)["state"] == "unknown"
    path.write_text("[1]", encoding="utf-8")
    assert health.read_health(path)["state"] == "unknown"
    health.write_health("ok", None, "m", path=path, now=1000)
    assert health.read_health(path, now=1010)["state"] == "ok"
    assert health.read_health(path, now=1000 + health.STALE_SECONDS + 1)["state"] == "unknown"


def test_problem_message_names_the_model_only_when_degraded(tmp_path):
    path = tmp_path / "h.json"
    health.write_health("ok", None, "qwen3:0.6b", path=path)
    assert health.local_model_problem(path) is None
    health.write_health("degraded", health.MODEL_MISSING, "qwen3:0.6b", path=path)
    assert "qwen3:0.6b" in health.local_model_problem(path)


async def test_health_endpoint_stays_ok_while_the_model_is_degraded():
    from aiohttp.test_utils import TestClient, TestServer

    from tests.test_server_app import build_server

    health.write_health("degraded", health.MISSING_BINARY, "qwen3:0.6b")
    server = build_server()
    server._hello_config["provider"] = "ollama"
    async with TestClient(TestServer(server.app)) as client:
        data = await (await client.get("/api/health")).json()
    # `ok` manda en el supervisor: false reiniciaria Telegram sin motivo.
    assert data["ok"] is True
    assert data["model"]["state"] == "degraded"
    assert "llama-server.exe" in data["model"]["message"]


def test_provider_panel_reports_degraded_instead_of_online(monkeypatch):
    from app.ui import provider_status
    from tests.test_provider_status import _settings

    monkeypatch.setattr(provider_status.urllib.request, "urlopen", lambda *a, **k: object())
    health.write_health("degraded", health.MISSING_BINARY, "qwen3:0.6b")
    rows = provider_status.build_provider_status(_settings(ollama_enabled=True), router=None)
    row = next(r for r in rows if r["id"] == "ollama")
    assert row["status"] == "degraded"
    assert "EN LÍNEA" not in row["text"]
