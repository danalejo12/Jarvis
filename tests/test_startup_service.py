from __future__ import annotations

import winreg

import pytest

from app.core.startup_service import StartupProvider, StartupService, WindowsStartupProvider, default_exe_path, default_server_exe_path

# Subclave descartable bajo HKCU\Software — nunca toca la clave Run real del
# usuario (mismo criterio que tests/test_autostart.py).
_TEST_KEY_PATH = r"Software\JARVIS_TEST_STARTUP_SERVICE\Run"


@pytest.fixture
def real_provider():
    provider = WindowsStartupProvider(root=winreg.HKEY_CURRENT_USER, key_path=_TEST_KEY_PATH)
    yield provider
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
    except (FileNotFoundError, OSError):
        pass
    try:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, r"Software\JARVIS_TEST_STARTUP_SERVICE")
    except (FileNotFoundError, OSError):
        pass


class _FakeProvider(StartupProvider):
    def __init__(self, *, raise_on_enable: bool = False, raise_on_disable: bool = False, stuck_enabled: bool = False) -> None:
        self._enabled = False
        self._raise_on_enable = raise_on_enable
        self._raise_on_disable = raise_on_disable
        self._stuck_enabled = stuck_enabled  # is_enabled() nunca refleja el cambio real -> falla verificación

    def enable(self, exe_path: str) -> None:
        if self._raise_on_enable:
            raise OSError("acceso denegado (simulado)")
        if not self._stuck_enabled:
            self._enabled = True

    def disable(self) -> None:
        if self._raise_on_disable:
            raise OSError("acceso denegado (simulado)")
        if not self._stuck_enabled:
            self._enabled = False

    def is_enabled(self) -> bool:
        return self._stuck_enabled or self._enabled


# --- WindowsStartupProvider real (registro real, subclave descartable) ------


def test_windows_provider_enable_writes_the_real_registry(real_provider):
    real_provider.enable(r"C:\JARVIS\JARVIS.exe")

    assert real_provider.is_enabled() is True


def test_windows_provider_disable_removes_the_real_entry(real_provider):
    real_provider.enable(r"C:\JARVIS\JARVIS.exe")
    real_provider.disable()

    assert real_provider.is_enabled() is False


def test_windows_provider_starts_disabled(real_provider):
    assert real_provider.is_enabled() is False


# --- StartupService sobre el provider real -----------------------------------


def test_service_enable_startup_succeeds_and_verifies_against_the_real_registry(real_provider):
    service = StartupService(real_provider)

    result = service.enable_startup(r"C:\JARVIS\JARVIS.exe")

    assert result.success is True
    assert result.verified is True
    assert service.verify_startup_registration() is True


def test_service_disable_startup_succeeds_and_verifies(real_provider):
    service = StartupService(real_provider)
    service.enable_startup(r"C:\JARVIS\JARVIS.exe")

    result = service.disable_startup()

    assert result.success is True
    assert result.verified is True
    assert service.verify_startup_registration() is False


def test_service_uses_default_exe_path_when_none_given(real_provider):
    service = StartupService(real_provider)

    result = service.enable_startup()

    assert result.success is True


# --- StartupService con fallas reales simuladas (sin mockear winreg) --------


def test_service_reports_startup_configuration_failed_when_provider_raises_on_enable():
    service = StartupService(_FakeProvider(raise_on_enable=True))

    result = service.enable_startup("x")

    assert result.success is False
    assert "STARTUP_CONFIGURATION_FAILED" in result.message


def test_service_reports_startup_configuration_failed_when_provider_raises_on_disable():
    service = StartupService(_FakeProvider(raise_on_disable=True, stuck_enabled=False))

    result = service.disable_startup()

    assert result.success is False
    assert "STARTUP_CONFIGURATION_FAILED" in result.message


def test_service_reports_failure_when_write_succeeds_but_verification_does_not_confirm_it():
    """No basta con "no lanzó excepción" — si is_enabled() no confirma el
    cambio real después de escribir, se reporta como fallo honesto."""
    service = StartupService(_FakeProvider(stuck_enabled=False))
    provider = service._provider
    # Fuerza que enable() "funcione" pero is_enabled() nunca lo refleje.
    provider.enable = lambda exe_path: None  # no cambia _enabled

    result = service.enable_startup("x")

    assert result.success is False
    assert "STARTUP_CONFIGURATION_FAILED" in result.message


def test_service_never_reports_success_without_real_verification():
    """Caso general: cualquier combinación donde is_enabled() no coincide
    con lo pedido nunca produce success=True — ninguna forma de "Listo."
    fingido."""
    service = StartupService(_FakeProvider(stuck_enabled=True))  # siempre reporta enabled=True

    disable_result = service.disable_startup()

    assert disable_result.success is False


def test_is_startup_enabled_reflects_the_provider():
    service = StartupService(_FakeProvider())

    assert service.is_startup_enabled() is False


# --- default_exe_path ---------------------------------------------------


def test_default_exe_path_points_to_main_py_in_dev_mode():
    path = default_exe_path()

    assert "main.py" in path
    assert "--gui" in path


def test_default_server_exe_path_points_to_main_py_in_dev_mode():
    path = default_server_exe_path()

    assert "main.py" in path
    assert "--server" in path
