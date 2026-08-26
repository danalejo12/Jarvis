from __future__ import annotations

import winreg

import pytest

from app.core.autostart import disable_autostart, enable_autostart, is_autostart_enabled

# Subclave descartable bajo HKCU\Software — nunca se toca la clave Run real
# del usuario. root/key_path son parámetros inyectables de autostart.py
# específicamente para esto.
_TEST_KEY_PATH = r"Software\JARVIS_TEST_AUTOSTART\Run"


@pytest.fixture
def test_key():
    yield {"root": winreg.HKEY_CURRENT_USER, "key_path": _TEST_KEY_PATH}
    # limpieza: borra la subclave de prueba entera, sin importar en qué
    # estado haya quedado (idempotente, tolera que ya no exista nada).
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _TEST_KEY_PATH, 0, winreg.KEY_SET_VALUE) as key:
            try:
                winreg.DeleteValue(key, "JARVIS")
            except FileNotFoundError:
                pass
    except FileNotFoundError:
        pass
    try:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, _TEST_KEY_PATH)
    except FileNotFoundError:
        pass
    try:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, r"Software\JARVIS_TEST_AUTOSTART")
    except (FileNotFoundError, OSError):
        pass


def test_is_disabled_by_default(test_key):
    assert is_autostart_enabled(**test_key) is False


def test_enable_makes_it_enabled(test_key):
    enable_autostart(r"C:\JARVIS\JARVIS.exe", **test_key)

    assert is_autostart_enabled(**test_key) is True


def test_disable_after_enable_makes_it_disabled_again(test_key):
    enable_autostart(r"C:\JARVIS\JARVIS.exe", **test_key)
    disable_autostart(**test_key)

    assert is_autostart_enabled(**test_key) is False


def test_enable_is_idempotent(test_key):
    enable_autostart(r"C:\JARVIS\JARVIS.exe", **test_key)
    enable_autostart(r"C:\JARVIS\JARVIS.exe", **test_key)  # no debe lanzar

    assert is_autostart_enabled(**test_key) is True


def test_disable_without_ever_enabling_does_not_raise(test_key):
    disable_autostart(**test_key)  # no debe lanzar

    assert is_autostart_enabled(**test_key) is False


def test_enable_stores_the_exact_exe_path(test_key):
    enable_autostart(r"C:\Program Files\JARVIS\JARVIS.exe", **test_key)

    with winreg.OpenKey(test_key["root"], test_key["key_path"], 0, winreg.KEY_READ) as key:
        value, _ = winreg.QueryValueEx(key, "JARVIS")

    assert value == r"C:\Program Files\JARVIS\JARVIS.exe"


def _count_values(root: int, key_path: str) -> int:
    try:
        with winreg.OpenKey(root, key_path, 0, winreg.KEY_READ) as key:
            _, count, _ = winreg.QueryInfoKey(key)
            return count
    except FileNotFoundError:
        return 0


def test_enable_disable_enable_never_creates_duplicate_entries(test_key):
    """Pedido explícito de Fase E: enable / disable / enable de nuevo no
    debe dejar más de un valor bajo la clave Run — `SetValueEx` sobreescribe
    el mismo nombre de valor ("JARVIS"), nunca agrega uno nuevo."""
    enable_autostart(r"C:\JARVIS\JARVIS.exe", **test_key)
    disable_autostart(**test_key)
    enable_autostart(r"C:\JARVIS\JARVIS.exe", **test_key)

    assert _count_values(test_key["root"], test_key["key_path"]) == 1
    assert is_autostart_enabled(**test_key) is True


def test_enable_twice_with_different_paths_still_leaves_a_single_value(test_key):
    enable_autostart(r"C:\old\JARVIS.exe", **test_key)
    enable_autostart(r"C:\new\JARVIS.exe", **test_key)

    assert _count_values(test_key["root"], test_key["key_path"]) == 1
    with winreg.OpenKey(test_key["root"], test_key["key_path"], 0, winreg.KEY_READ) as key:
        value, _ = winreg.QueryValueEx(key, "JARVIS")
    assert value == r"C:\new\JARVIS.exe"
