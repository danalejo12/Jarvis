from __future__ import annotations

from typing import Callable

from pynput import keyboard

DEFAULT_COMBO = "<ctrl>+<alt>+j"


class GlobalHotkeyListener:
    """Hotkey global (funciona aunque JARVIS no tenga el foco) vía
    `pynput.keyboard.GlobalHotKeys` — ya es una dependencia del proyecto
    (usada por `PushToTalkRecorder`), así que esto no agrega ninguna
    librería nueva.

    `combo` usa la sintaxis de pynput, ej. "<ctrl>+<alt>+j" (default).
    """

    def __init__(self, combo: str, on_trigger: Callable[[], None]) -> None:
        self._combo = combo
        self._hotkeys = keyboard.GlobalHotKeys({combo: on_trigger})

    def start(self) -> None:
        self._hotkeys.start()

    def stop(self) -> None:
        self._hotkeys.stop()
