from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from app.tools import apps as apps_module
from app.tools.apps import CloseAppTool, ListRunningAppsTool, OpenAppTool


async def test_open_app_calls_startfile(monkeypatch):
    called_with: list[str] = []
    monkeypatch.setattr(apps_module.os, "startfile", lambda target: called_with.append(target))

    result = await OpenAppTool().execute(objetivo="notepad")

    assert result.success is True
    assert called_with == ["notepad"]


async def test_open_app_reports_os_error(monkeypatch):
    def _raise(target: str) -> None:
        raise OSError("no encontrado")

    monkeypatch.setattr(apps_module.os, "startfile", _raise)

    result = await OpenAppTool().execute(objetivo="no-existe.exe")

    assert result.success is False
    assert "no encontrado" in result.error


class _FakeProcess:
    def __init__(self, pid: int, name: str, fails: bool = False) -> None:
        self.info = {"pid": pid, "name": name}
        self._fails = fails
        self.terminated = False

    def terminate(self) -> None:
        if self._fails:
            raise apps_module.psutil.Error()
        self.terminated = True


async def test_close_app_terminates_matching_processes(monkeypatch):
    procs = [
        _FakeProcess(1, "notepad.exe"),
        _FakeProcess(2, "chrome.exe"),
        _FakeProcess(3, "Notepad.exe"),
    ]
    monkeypatch.setattr(apps_module.psutil, "process_iter", lambda fields: procs)

    result = await CloseAppTool().execute(nombre_proceso="notepad.exe")

    assert result.success is True
    assert procs[0].terminated is True
    assert procs[2].terminated is True
    assert procs[1].terminated is False


async def test_close_app_reports_when_no_match(monkeypatch):
    monkeypatch.setattr(apps_module.psutil, "process_iter", lambda fields: [])

    result = await CloseAppTool().execute(nombre_proceso="no-existe.exe")

    assert result.success is False


async def test_list_running_apps_returns_sorted_names(monkeypatch):
    procs = [SimpleNamespace(info={"name": "chrome.exe"}), SimpleNamespace(info={"name": "notepad.exe"})]
    monkeypatch.setattr(apps_module.psutil, "process_iter", lambda fields: procs)

    result = await ListRunningAppsTool().execute()

    assert result.success is True
    assert result.output == "chrome.exe, notepad.exe"
