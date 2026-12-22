"""The WhatsApp maintainer shares its service and never persists credentials."""
from __future__ import annotations

import asyncio
import json
import threading
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest


async def _one_tick(monkeypatch, tmp_path, service, inspect):
    from app.whatsapp import lifecycle

    async def sleep(delay):
        inspect(delay)
        raise asyncio.CancelledError

    monkeypatch.setattr(lifecycle.asyncio, "sleep", sleep)
    with pytest.raises(asyncio.CancelledError):
        await lifecycle.maintain_whatsapp(service, tmp_path / "status.json", tmp_path / "qr.png")
    service.stop.assert_awaited_once()


def _service(status=None, qr=None, success=True):
    return SimpleNamespace(
        ensure_running=AsyncMock(return_value=SimpleNamespace(success=success)),
        status=AsyncMock(return_value=status or {"stage": "starting", "connected": False}),
        qr=AsyncMock(return_value=qr or {"qr": None}),
        stop=AsyncMock(),
    )


async def test_saved_session_connected_masks_number_and_removes_stale_qr(monkeypatch, tmp_path):
    (tmp_path / "qr.png").write_bytes(b"expired")
    service = _service({"stage": "connected", "connected": True, "phone": "573001234567", "token": "private-token"})
    def inspect(delay):
        stored = json.loads((tmp_path / "status.json").read_text())
        assert stored["connected"] is True and stored["stage"] == "connected"
        assert stored["phone_masked"] == "****4567"
        assert "573001234567" not in json.dumps(stored) and "private-token" not in json.dumps(stored)
        assert not (tmp_path / "qr.png").exists()
        assert delay == 10
    await _one_tick(monkeypatch, tmp_path, service, inspect)
    service.qr.assert_not_awaited()


async def test_scan_qr_is_local_png_and_raw_qr_never_in_status(monkeypatch, tmp_path):
    from PIL import Image

    service = _service({"stage": "waiting_for_scan"}, {"qr": "private-pairing-code"})
    def inspect(delay):
        stored = (tmp_path / "status.json").read_text()
        assert "private-pairing-code" not in stored
        assert json.loads(stored)["qr_available"] is True
        with Image.open(tmp_path / "qr.png") as image:
            assert image.format == "PNG"
        assert delay == 2.5
    await _one_tick(monkeypatch, tmp_path, service, inspect)
    assert not (tmp_path / "qr.png").exists()


async def test_missing_qr_removes_stale_png(monkeypatch, tmp_path):
    (tmp_path / "qr.png").write_bytes(b"old")
    service = _service({"stage": "waiting_for_scan"})
    def inspect(delay):
        assert not (tmp_path / "qr.png").exists()
        assert json.loads((tmp_path / "status.json").read_text())["qr_available"] is False
    await _one_tick(monkeypatch, tmp_path, service, inspect)


async def test_transient_failure_retries_without_logging_secrets(monkeypatch, tmp_path, caplog):
    from app.whatsapp import lifecycle

    service = _service({"stage": "connected", "connected": True})
    service.ensure_running.side_effect = [RuntimeError("secret-in-exception"), SimpleNamespace(success=True)]
    calls = []
    async def sleep(delay):
        calls.append(delay)
        if len(calls) == 2:
            raise asyncio.CancelledError
    monkeypatch.setattr(lifecycle.asyncio, "sleep", sleep)
    with pytest.raises(asyncio.CancelledError):
        await lifecycle.maintain_whatsapp(service, tmp_path / "status.json", tmp_path / "qr.png")
    assert calls == [2.5, 10]
    assert service.ensure_running.await_count == 2
    assert "secret-in-exception" not in caplog.text
    service.stop.assert_awaited_once()


async def test_unsuccessful_start_does_not_query_bridge(monkeypatch, tmp_path):
    service = _service(success=False)
    def inspect(delay):
        assert json.loads((tmp_path / "status.json").read_text())["stage"] == "starting"
        assert delay == 2.5
    await _one_tick(monkeypatch, tmp_path, service, inspect)
    service.status.assert_not_awaited()


async def test_rotating_qr_updates_png_once_per_value_then_cleans_on_connection(monkeypatch, tmp_path):
    from app.whatsapp import lifecycle

    service = _service()
    service.status.side_effect = [{"stage": "waiting_for_scan"}] * 3 + [{"stage": "connected"}]
    service.qr.side_effect = [{"qr": "first"}, {"qr": "first"}, {"qr": "second"}]
    values = []
    def save(path, value):
        values.append(value)
        path.write_text(value)
    calls = 0
    async def sleep(delay):
        nonlocal calls
        calls += 1
        if calls == 4:
            assert not (tmp_path / "qr.png").exists()
            raise asyncio.CancelledError
    monkeypatch.setattr(lifecycle, "_save_qr", save)
    monkeypatch.setattr(lifecycle.asyncio, "sleep", sleep)
    with pytest.raises(asyncio.CancelledError):
        await lifecycle.maintain_whatsapp(service, tmp_path / "status.json", tmp_path / "qr.png")
    assert values == ["first", "second"]
    assert not list(tmp_path.glob("*.tmp"))


async def test_cancel_during_qr_write_waits_then_removes_png(monkeypatch, tmp_path):
    from app.whatsapp import lifecycle

    service = _service({"stage": "waiting_for_scan"}, {"qr": "private-code"})
    entered, release = threading.Event(), threading.Event()
    def save(path, value):
        entered.set()
        assert release.wait(5)
        path.write_bytes(b"late-write")
    monkeypatch.setattr(lifecycle, "_save_qr", save)
    task = asyncio.create_task(lifecycle.maintain_whatsapp(service, tmp_path / "status.json", tmp_path / "qr.png"))
    assert await asyncio.to_thread(entered.wait, 5)
    task.cancel()
    release.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert not (tmp_path / "qr.png").exists()
    assert json.loads((tmp_path / "status.json").read_text())["stage"] == "stopped"
    service.stop.assert_awaited_once()
