from __future__ import annotations

from typing import Any

import pytest

from app.ui import tray as tray_module
from app.ui.tray import JarvisTray


class _FakeMenuItem:
    def __init__(self, text: str, action: Any, default: bool = False, **kwargs: Any) -> None:
        self.text = text
        self.action = action
        self.default = default


class _FakeMenu:
    def __init__(self, *items: Any) -> None:
        self.items = items


class _FakeIcon:
    def __init__(self, name: str, icon: Any = None, title: str | None = None, menu: Any = None) -> None:
        self.name = name
        self.icon = icon
        self.title = title
        self.menu = menu
        self.ran_detached = False
        self.stopped = False
        self.notifications: list[tuple[str, str]] = []

    def run_detached(self) -> None:
        self.ran_detached = True

    def stop(self) -> None:
        self.stopped = True

    def notify(self, message: str, title: str) -> None:
        self.notifications.append((message, title))


@pytest.fixture(autouse=True)
def patch_pystray(monkeypatch):
    monkeypatch.setattr(tray_module.pystray, "Icon", _FakeIcon)
    monkeypatch.setattr(tray_module.pystray, "MenuItem", _FakeMenuItem)
    monkeypatch.setattr(tray_module.pystray, "Menu", _FakeMenu)


def _tray(**overrides):
    calls: dict[str, int] = {"open": 0, "toggle": 0, "status": 0, "settings": 0, "exit": 0}
    tray = JarvisTray(
        on_open=overrides.get("on_open", lambda: calls.__setitem__("open", calls["open"] + 1)),
        on_toggle_listen=overrides.get("on_toggle_listen", lambda: calls.__setitem__("toggle", calls["toggle"] + 1)),
        on_show_status=overrides.get("on_show_status", lambda: calls.__setitem__("status", calls["status"] + 1)),
        on_open_settings=overrides.get("on_open_settings", lambda: calls.__setitem__("settings", calls["settings"] + 1)),
        on_exit=overrides.get("on_exit", lambda: calls.__setitem__("exit", calls["exit"] + 1)),
    )
    return tray, calls


def test_menu_has_the_expected_items_in_order():
    tray, _ = _tray()

    labels = [item.text for item in tray._icon.menu.items]

    assert labels == ["Abrir", "Escuchar / Pausar escucha", "Estado", "Configuración", "Salir"]
    assert tray._icon.menu.items[0].default is True


def test_open_menu_item_calls_injected_callback():
    tray, calls = _tray()

    tray._icon.menu.items[0].action(icon=None, item=None)

    assert calls["open"] == 1


def test_toggle_listen_menu_item_calls_injected_callback():
    tray, calls = _tray()

    tray._icon.menu.items[1].action()

    assert calls["toggle"] == 1


def test_exit_menu_item_calls_injected_callback():
    tray, calls = _tray()

    tray._icon.menu.items[4].action()

    assert calls["exit"] == 1


def test_run_detached_delegates_to_the_underlying_icon():
    tray, _ = _tray()

    tray.run_detached()

    assert tray._icon.ran_detached is True


def test_stop_delegates_to_the_underlying_icon():
    tray, _ = _tray()

    tray.stop()

    assert tray._icon.stopped is True


def test_notify_delegates_to_the_underlying_icon():
    tray, _ = _tray()

    tray.notify("hola", title="JARVIS")

    assert tray._icon.notifications == [("hola", "JARVIS")]


def test_notify_swallows_errors_instead_of_raising():
    tray, _ = _tray()

    def _raise(*_a, **_k):
        raise RuntimeError("sin soporte de notificaciones en este entorno")

    tray._icon.notify = _raise

    tray.notify("hola")  # no debe lanzar
