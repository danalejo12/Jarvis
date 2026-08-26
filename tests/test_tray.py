from __future__ import annotations

from typing import Any

import pytest

from app.ui import tray as tray_module
from app.ui.tray import JarvisTray


class _FakeMenuItem:
    def __init__(
        self, text: str, action: Any, checked: Any = None, enabled: Any = True, default: bool = False, **kwargs: Any
    ) -> None:
        self.text = text
        self.action = action
        self._checked = checked
        self._enabled = enabled
        self.default = default

    @property
    def checked(self) -> bool | None:
        return self._checked(self) if callable(self._checked) else self._checked

    @property
    def enabled(self) -> bool:
        return self._enabled(self) if callable(self._enabled) else self._enabled

    @property
    def submenu(self) -> "_FakeMenu | None":
        return self.action if isinstance(self.action, _FakeMenu) else None


class _Separator:
    pass


class _FakeMenu:
    SEPARATOR = _Separator()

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
    calls: dict[str, int] = {
        "open": 0, "new_chat": 0, "start_task": 0, "cancel_task": 0,
        "toggle": 0, "status": 0, "settings": 0, "restart": 0, "exit": 0,
    }

    def _bump(key: str) -> Any:
        return lambda: calls.__setitem__(key, calls[key] + 1)

    tray = JarvisTray(
        on_open=overrides.get("on_open", _bump("open")),
        on_new_chat=overrides.get("on_new_chat", _bump("new_chat")),
        on_start_agent_task=overrides.get("on_start_agent_task", _bump("start_task")),
        on_cancel_task=overrides.get("on_cancel_task", _bump("cancel_task")),
        is_task_active=overrides.get("is_task_active", lambda: False),
        on_toggle_listen=overrides.get("on_toggle_listen", _bump("toggle")),
        is_listening=overrides.get("is_listening", lambda: False),
        on_show_status=overrides.get("on_show_status", _bump("status")),
        on_open_settings=overrides.get("on_open_settings", _bump("settings")),
        on_restart=overrides.get("on_restart", _bump("restart")),
        on_exit=overrides.get("on_exit", _bump("exit")),
    )
    return tray, calls


def _items(tray) -> list[Any]:
    return list(tray._icon.menu.items)


def test_menu_has_the_expected_top_level_items_in_order():
    tray, _ = _tray()

    labels = [item.text for item in _items(tray) if not isinstance(item, _Separator)]

    assert labels == [
        "Abrir JARVIS",
        "Nueva conversación",
        "Iniciar tarea de agente",
        "Pausar / detener tarea",
        "Voz",
        "Estado del sistema",
        "Configuración",
        "Reiniciar",
        "Salir",
    ]
    assert _items(tray)[0].default is True


def test_open_menu_item_calls_injected_callback():
    tray, calls = _tray()

    _items(tray)[0].action(icon=None, item=None)

    assert calls["open"] == 1


def test_new_chat_menu_item_calls_injected_callback():
    tray, calls = _tray()

    _items(tray)[1].action()

    assert calls["new_chat"] == 1


def test_start_agent_task_menu_item_calls_injected_callback():
    tray, calls = _tray()

    _items(tray)[2].action()

    assert calls["start_task"] == 1


def test_cancel_task_menu_item_calls_injected_callback():
    tray, calls = _tray()

    _items(tray)[3].action()

    assert calls["cancel_task"] == 1


def test_cancel_task_menu_item_reflects_whether_a_task_is_active():
    tray_inactive, _ = _tray(is_task_active=lambda: False)
    tray_active, _ = _tray(is_task_active=lambda: True)

    assert _items(tray_inactive)[3].enabled is False
    assert _items(tray_active)[3].enabled is True


def test_voice_submenu_contains_listening_toggle():
    tray, calls = _tray()

    voice_item = _items(tray)[5]
    assert voice_item.text == "Voz"
    submenu_items = list(voice_item.submenu.items)
    assert len(submenu_items) == 1
    assert submenu_items[0].text == "Escuchando"

    submenu_items[0].action()

    assert calls["toggle"] == 1


def test_listening_checkbox_reflects_real_listening_state():
    tray_off, _ = _tray(is_listening=lambda: False)
    tray_on, _ = _tray(is_listening=lambda: True)

    assert _items(tray_off)[5].submenu.items[0].checked is False
    assert _items(tray_on)[5].submenu.items[0].checked is True


def test_show_status_menu_item_calls_injected_callback():
    tray, calls = _tray()

    _items(tray)[7].action()

    assert calls["status"] == 1


def test_open_settings_menu_item_calls_injected_callback():
    tray, calls = _tray()

    _items(tray)[9].action()

    assert calls["settings"] == 1


def test_restart_menu_item_calls_injected_callback():
    tray, calls = _tray()

    _items(tray)[11].action()

    assert calls["restart"] == 1


def test_exit_menu_item_calls_injected_callback():
    tray, calls = _tray()

    _items(tray)[12].action()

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
