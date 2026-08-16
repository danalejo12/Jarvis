from __future__ import annotations

from typing import Any

import pytest

from app.ui import hotkey as hotkey_module
from app.ui.hotkey import DEFAULT_COMBO, GlobalHotkeyListener


class _FakeGlobalHotKeys:
    def __init__(self, hotkeys: dict[str, Any]) -> None:
        self.hotkeys = hotkeys
        self.started = False
        self.stopped = False

    def start(self) -> None:
        self.started = True

    def stop(self) -> None:
        self.stopped = True


@pytest.fixture(autouse=True)
def patch_pynput(monkeypatch):
    monkeypatch.setattr(hotkey_module.keyboard, "GlobalHotKeys", _FakeGlobalHotKeys)


def test_registers_the_given_combo_with_the_callback():
    triggered: list[None] = []
    listener = GlobalHotkeyListener("<ctrl>+<alt>+j", lambda: triggered.append(None))

    assert list(listener._hotkeys.hotkeys.keys()) == ["<ctrl>+<alt>+j"]
    listener._hotkeys.hotkeys["<ctrl>+<alt>+j"]()

    assert triggered == [None]


def test_start_and_stop_delegate_to_the_underlying_listener():
    listener = GlobalHotkeyListener(DEFAULT_COMBO, lambda: None)

    listener.start()
    assert listener._hotkeys.started is True

    listener.stop()
    assert listener._hotkeys.stopped is True


def test_default_combo_is_ctrl_alt_j():
    assert DEFAULT_COMBO == "<ctrl>+<alt>+j"
