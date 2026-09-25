"""Tests del gestión de proceso del bridge de WhatsApp (Etapa 3).

El Popen real se reemplaza por un falso y el cliente por otro falso: nunca
se arranca node de verdad ni se toca `whatsapp/auth`. Cobertura 100% de
líneas y ramas en `app/whatsapp/service.py`.
"""
from __future__ import annotations

import asyncio
import os
import subprocess
from pathlib import Path

import pytest

import app.whatsapp.service as service_module
from app.whatsapp.client import WhatsAppBridgeError
from app.whatsapp.service import WhatsAppBridgeService


class _FakeProc:
    def __init__(
        self,
        cmd,
        *,
        cwd=None,
        env=None,
        stdout=None,
        stderr=None,
        creationflags=None,
        poll_sequence=None,
        terminate_raises=None,
        wait_raises=None,
        kill_raises=None,
    ) -> None:
        self.cmd = cmd
        self.cwd = cwd
        self.env = env
        self.stdout = stdout
        self.stderr = stderr
        self.creationflags = creationflags
        self._poll_results = list(poll_sequence or [None])
        self._terminate_raises = terminate_raises
        self._wait_raises = wait_raises
        self._kill_raises = kill_raises
        self.terminated = False
        self.killed = False

    def poll(self):
        return self._poll_results[0] if self._poll_results else 0

    def wait(self, timeout=None):
        del timeout
        if self._wait_raises is not None:
            raise self._wait_raises
        return 0

    def terminate(self) -> None:
        if self._terminate_raises is not None:
            raise self._terminate_raises
        self.terminated = True
        if self._poll_results and self._poll_results[0] is None:
            self._poll_results[0] = 0

    def kill(self) -> None:
        if self._kill_raises is not None:
            raise self._kill_raises
        self.killed = True
        if self._poll_results and self._poll_results[0] is None:
            self._poll_results[0] = -9


class _FakeClient:
    def __init__(self, *, healthy=True, status_data=None, qr_data=None, send_data=None, messages_data=None) -> None:
        self._healthy = healthy
        self._status = status_data or {"stage": "connected"}
        self._qr = qr_data or {"stage": "waiting_for_scan", "qr": "QRCODE"}
        self._send = send_data or {"id": "MSG1"}
        self._messages = messages_data or {"messages": []}
        self.calls: list[str] = []

    async def health(self) -> bool:
        self.calls.append("health")
        return self._healthy

    async def status(self):
        self.calls.append("status")
        return self._status

    async def send(self, to, text):
        self.calls.append(f"send:{to}:{text}")
        return self._send

    async def qr(self):
        self.calls.append("qr")
        return self._qr

    async def messages(self):
        self.calls.append("messages")
        return self._messages

    async def logout(self):
        self.calls.append("logout")
        return {}


@pytest.fixture
def available_bridge(tmp_path, monkeypatch) -> tuple[Path, Path, list, dict]:
    """Crea un `whatsapp/` falso con bridge.js y un node_bin falso."""
    bridge_dir = tmp_path / "whatsapp"
    bridge_dir.mkdir()
    (bridge_dir / "bridge.js").write_text("// fake", encoding="utf-8")
    node_bin = tmp_path / "node.exe"
    node_bin.write_text("", encoding="utf-8")

    procs: list = []
    last_kwargs: dict = {}

    def fake_popen(cmd, **kwargs):
        procs.append(cmd)
        last_kwargs.update(kwargs)
        return _FakeProc(cmd, **kwargs)

    monkeypatch.setattr(service_module.subprocess, "Popen", fake_popen)
    return bridge_dir, node_bin, procs, last_kwargs


def _make_service(bridge_dir, node_bin, *, client=None, health_delay=0.0, health_tries=3) -> WhatsAppBridgeService:
    return WhatsAppBridgeService(
        port=8650,
        bridge_dir=bridge_dir,
        node_bin=str(node_bin),
        client=client if client is not None else _FakeClient(),
        health_delay=health_delay,
        health_tries=health_tries,
    )


# --- disponibilidad ---------------------------------------------------------


def test_bridge_available_true_when_node_and_bridge_exist(available_bridge):
    bridge_dir, node_bin, _, _ = available_bridge

    assert _make_service(bridge_dir, node_bin).bridge_available() is True


def test_bridge_available_false_when_bridge_js_missing(available_bridge, tmp_path):
    bridge_dir, node_bin, _, _ = available_bridge
    (bridge_dir / "bridge.js").unlink()

    assert _make_service(bridge_dir, node_bin).bridge_available() is False


def test_bridge_available_false_when_node_missing(tmp_path, monkeypatch, available_bridge):
    bridge_dir, _, _, _ = available_bridge
    missing = tmp_path / "no_existe.exe"
    monkeypatch.setattr(service_module.shutil, "which", lambda *a, **k: None)

    assert _make_service(bridge_dir, missing).bridge_available() is False


# --- is_running / ensure_running ----------------------------------------------


async def test_is_running_false_before_start(available_bridge):
    bridge_dir, node_bin, _, _ = available_bridge

    assert _make_service(bridge_dir, node_bin).is_running() is False


async def test_ensure_running_when_not_running_starts_the_bridge(available_bridge):
    bridge_dir, node_bin, procs, kwargs = available_bridge
    service = _make_service(bridge_dir, node_bin, client=_FakeClient(healthy=True))

    result = await service.ensure_running()

    assert result.success is True
    assert result.running is True
    assert procs[0][0] == str(node_bin)
    assert str(procs[0][1]).endswith("bridge.js")
    assert kwargs["cwd"] == str(bridge_dir)
    assert kwargs["env"]["PORT"] == "8650"
    assert kwargs["env"]["AUTH_DIR"] == str(bridge_dir / "auth")
    assert service.is_running() is True


async def test_ensure_running_when_already_running_returns_ok(available_bridge):
    bridge_dir, node_bin, _, _ = available_bridge
    service = _make_service(bridge_dir, node_bin, client=_FakeClient(healthy=True))
    await service.ensure_running()

    again = await service.ensure_running()

    assert again.success is True
    assert again.running is True
    assert "ya está corriendo" in again.message


# --- start ---------------------------------------------------------------------


async def test_start_fails_when_bridge_not_available(available_bridge, tmp_path):
    (available_bridge[0] / "bridge.js").unlink()
    bridge_dir, node_bin, _, _ = available_bridge

    result = await _make_service(bridge_dir, node_bin).start()

    assert result.success is False
    assert "NOT_AVAILABLE" in result.message


async def test_start_when_already_running_returns_ok(available_bridge):
    bridge_dir, node_bin, _, _ = available_bridge
    service = _make_service(bridge_dir, node_bin, client=_FakeClient(healthy=True))
    await service.ensure_running()
    service._proc._poll_results = [None]

    result = await service.start()

    assert result.success is True
    assert "ya está corriendo" in result.message


async def test_start_fails_and_stops_when_healthcheck_never_passes(available_bridge):
    bridge_dir, node_bin, procs, _ = available_bridge
    service = _make_service(
        bridge_dir, node_bin, client=_FakeClient(healthy=False), health_tries=2, health_delay=0.0
    )

    result = await service.start()

    assert result.success is False
    assert "START_FAILED" in result.message
    assert len(procs) == 1
    assert service.is_running() is False  # el fallo detiene el proceso


async def test_start_waits_multiple_health_tries_before_succeeding(available_bridge):
    bridge_dir, node_bin, _, _ = available_bridge

    class _SlowClient:
        def __init__(self) -> None:
            self._tries = 0

        async def health(self) -> bool:
            self._tries += 1
            return self._tries >= 2

    service = _make_service(bridge_dir, node_bin, client=_SlowClient(), health_delay=0.0, health_tries=3)

    result = await service.start()

    assert result.success is True
    assert service.is_running() is True


# --- stop ------------------------------------------------------------------------


async def test_stop_returns_false_without_process():
    service = WhatsAppBridgeService(port=8650)

    assert await service.stop() is False


async def test_stop_returns_false_when_process_already_finished(available_bridge):
    bridge_dir, node_bin, _, _ = available_bridge
    service = _make_service(bridge_dir, node_bin, client=_FakeClient(healthy=True))
    await service.ensure_running()
    service._proc._poll_results = [0]  # ya terminó

    assert await service.stop() is False


async def test_stop_terminates_running_process(available_bridge):
    bridge_dir, node_bin, _, _ = available_bridge
    service = _make_service(bridge_dir, node_bin, client=_FakeClient(healthy=True))
    await service.ensure_running()

    stopped = await service.stop()

    assert stopped is True
    assert service._proc is None
    assert service.is_running() is False


async def test_stop_kills_when_terminate_fails(available_bridge):
    bridge_dir, node_bin, _, _ = available_bridge
    service = _make_service(bridge_dir, node_bin, client=_FakeClient(healthy=True))
    await service.ensure_running()
    proc = service._proc
    proc._terminate_raises = OSError("access denied")

    stopped = await service.stop()

    assert stopped is True
    assert proc.killed is True


async def test_stop_kills_when_wait_times_out(available_bridge):
    bridge_dir, node_bin, _, _ = available_bridge
    service = _make_service(bridge_dir, node_bin, client=_FakeClient(healthy=True))
    await service.ensure_running()
    service._proc._wait_raises = subprocess.TimeoutExpired("bridge", 5)

    stopped = await service.stop()

    assert stopped is True


async def test_stop_ignores_kill_failure(available_bridge):
    bridge_dir, node_bin, _, _ = available_bridge
    service = _make_service(bridge_dir, node_bin, client=_FakeClient(healthy=True))
    await service.ensure_running()
    proc = service._proc
    proc._terminate_raises = OSError("denegado")
    proc._kill_raises = OSError("también denegado")

    stopped = await service.stop()

    assert stopped is True
    assert proc.killed is False


# --- reenvío al cliente ---------------------------------------------------------------


async def test_operations_delegate_to_client(available_bridge):
    bridge_dir, node_bin, _, _ = available_bridge
    client = _FakeClient()
    service = _make_service(bridge_dir, node_bin, client=client)

    assert (await service.status())["stage"] == "connected"
    assert (await service.send("54911", "hola"))["id"] == "MSG1"
    assert (await service.qr())["qr"] == "QRCODE"
    assert (await service.messages())["messages"] == []
    assert await service.logout() == {}

    assert client.calls == [
        "status",
        "send:54911:hola",
        "qr",
        "messages",
        "logout",
    ]