from __future__ import annotations

from typing import Any

from app.tools import windows as windows_module
from app.tools.windows import ListWindowsTool, WindowActionTool


async def test_list_windows_filters_blank_titles(monkeypatch):
    monkeypatch.setattr(windows_module.gw, "getAllTitles", lambda: ["JARVIS", "", "  ", "Bloc de notas"])

    result = await ListWindowsTool().execute()

    assert result.success is True
    assert result.output == "JARVIS\nBloc de notas"


async def test_list_windows_reports_when_empty(monkeypatch):
    monkeypatch.setattr(windows_module.gw, "getAllTitles", lambda: [])

    result = await ListWindowsTool().execute()

    assert result.success is True
    assert result.output == "No hay ventanas abiertas."


class _FakeWindow:
    def __init__(self, title: str) -> None:
        self.title = title
        self.calls: list[str] = []

    def activate(self) -> None:
        self.calls.append("activate")

    def minimize(self) -> None:
        self.calls.append("minimize")

    def maximize(self) -> None:
        self.calls.append("maximize")

    def restore(self) -> None:
        self.calls.append("restore")

    def close(self) -> None:
        self.calls.append("close")


async def test_window_action_focuses_matching_window(monkeypatch):
    window = _FakeWindow("Visual Studio Code")
    monkeypatch.setattr(windows_module.gw, "getWindowsWithTitle", lambda title: [window])

    result = await WindowActionTool().execute(titulo="Code", accion="enfocar")

    assert result.success is True
    assert window.calls == ["activate"]


async def test_window_action_reports_when_no_match(monkeypatch):
    monkeypatch.setattr(windows_module.gw, "getWindowsWithTitle", lambda title: [])

    result = await WindowActionTool().execute(titulo="No existe", accion="cerrar")

    assert result.success is False
