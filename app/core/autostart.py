from __future__ import annotations

import winreg

# HKCU (no HKLM): por-usuario, reversible, sin necesitar privilegios de
# administrador — el mecanismo estándar de Windows para autostart de una
# app de escritorio normal (Fase 12 Definitiva).
_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
_VALUE_NAME = "JARVIS"


def enable_autostart(exe_path: str, *, root: int = winreg.HKEY_CURRENT_USER, key_path: str = _RUN_KEY) -> None:
    with winreg.CreateKeyEx(root, key_path, 0, winreg.KEY_SET_VALUE) as key:
        winreg.SetValueEx(key, _VALUE_NAME, 0, winreg.REG_SZ, exe_path)


def disable_autostart(*, root: int = winreg.HKEY_CURRENT_USER, key_path: str = _RUN_KEY) -> None:
    try:
        with winreg.OpenKey(root, key_path, 0, winreg.KEY_SET_VALUE) as key:
            winreg.DeleteValue(key, _VALUE_NAME)
    except FileNotFoundError:
        pass  # ya estaba deshabilitado — idempotente


def is_autostart_enabled(*, root: int = winreg.HKEY_CURRENT_USER, key_path: str = _RUN_KEY) -> bool:
    try:
        with winreg.OpenKey(root, key_path, 0, winreg.KEY_READ) as key:
            winreg.QueryValueEx(key, _VALUE_NAME)
            return True
    except FileNotFoundError:
        return False
