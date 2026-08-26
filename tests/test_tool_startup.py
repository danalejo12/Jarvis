from __future__ import annotations

import winreg

import pytest

from app.core.startup_service import StartupProvider, StartupService, WindowsStartupProvider
from app.database.db import init_db
from app.interfaces.tool import RiskLevel
from app.security.audit import AuditLogger
from app.security.permissions import PermissionManager
from app.tools.startup import StartupControlTool
from app.tools.router import ToolRouter


class _FakeProvider(StartupProvider):
    def __init__(self) -> None:
        self._enabled = False
        self.enabled_with: str | None = None

    def enable(self, exe_path: str) -> None:
        self._enabled = True
        self.enabled_with = exe_path

    def disable(self) -> None:
        self._enabled = False

    def is_enabled(self) -> bool:
        return self._enabled


def _tool() -> tuple[StartupControlTool, _FakeProvider]:
    provider = _FakeProvider()
    tool = StartupControlTool(StartupService(provider))
    return tool, provider


async def test_estado_reports_disabled_by_default():
    tool, _ = _tool()

    result = await tool.execute(operacion="estado")

    assert result.success is True
    assert "desactivado" in result.output


async def test_activar_enables_and_reports_success():
    tool, provider = _tool()

    result = await tool.execute(operacion="activar")

    assert result.success is True
    assert provider.is_enabled() is True


async def test_desactivar_disables_and_reports_success():
    tool, provider = _tool()
    await tool.execute(operacion="activar")

    result = await tool.execute(operacion="desactivar")

    assert result.success is True
    assert provider.is_enabled() is False


async def test_estado_reflects_real_state_after_activar():
    tool, _ = _tool()
    await tool.execute(operacion="activar")

    result = await tool.execute(operacion="estado")

    assert "activado" in result.output


async def test_unknown_operation_fails_honestly():
    tool, _ = _tool()

    result = await tool.execute(operacion="volar")

    assert result.success is False
    assert "Operación desconocida" in result.error


class _AlwaysFailsProvider(StartupProvider):
    def enable(self, exe_path: str) -> None:
        raise OSError("acceso denegado (simulado)")

    def disable(self) -> None:
        pass

    def is_enabled(self) -> bool:
        return False


async def test_activar_reports_startup_configuration_failed_on_real_failure():
    tool = StartupControlTool(StartupService(_AlwaysFailsProvider()))

    result = await tool.execute(operacion="activar")

    assert result.success is False
    assert "STARTUP_CONFIGURATION_FAILED" in result.error


# --- riesgo / confirmación ------------------------------------------------


def test_estado_is_safe_risk():
    tool, _ = _tool()

    assert tool.risk_for({"operacion": "estado"}) == RiskLevel.SAFE


def test_activar_is_medium_risk():
    tool, _ = _tool()

    assert tool.risk_for({"operacion": "activar"}) == RiskLevel.MEDIUM


def test_desactivar_is_medium_risk():
    tool, _ = _tool()

    assert tool.risk_for({"operacion": "desactivar"}) == RiskLevel.MEDIUM


# --- seguridad: integración real con ToolRouter/PermissionManager -----------
# Confirma que "activar/desactivar inicio automático" no puede saltarse
# ToolRouter -> PermissionManager -> ConfirmationProvider -> AuditLogger —
# ninguna tool nueva de esta fase tiene un camino de ejecución paralelo.

_TEST_KEY_PATH = r"Software\JARVIS_TEST_STARTUP_TOOL\Run"


class _FakeConfirmation:
    def __init__(self, answer: bool) -> None:
        self.answer = answer
        self.asked = False

    async def confirm(self, message: str) -> bool:
        self.asked = True
        return self.answer


@pytest.fixture
def real_router_and_confirmation(tmp_path):
    provider = WindowsStartupProvider(root=winreg.HKEY_CURRENT_USER, key_path=_TEST_KEY_PATH)
    tool = StartupControlTool(StartupService(provider))
    confirmation = _FakeConfirmation(answer=True)
    db_path = tmp_path / "jarvis.db"
    init_db(db_path)
    permissions = PermissionManager(confirmation, AuditLogger(db_path), confirm_medium_risk=True)
    router = ToolRouter(permission_manager=permissions)
    router.register(tool)
    yield router, confirmation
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
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, r"Software\JARVIS_TEST_STARTUP_TOOL")
    except (FileNotFoundError, OSError):
        pass


async def test_activar_through_real_router_requires_real_confirmation(real_router_and_confirmation):
    router, confirmation = real_router_and_confirmation

    result = await router.execute("configurar_inicio_automatico", {"operacion": "activar"})

    assert confirmation.asked is True
    assert result.success is True


async def test_activar_through_real_router_is_denied_when_confirmation_refuses(real_router_and_confirmation):
    router, confirmation = real_router_and_confirmation
    confirmation.answer = False

    result = await router.execute("configurar_inicio_automatico", {"operacion": "activar"})

    assert result.success is False
    assert result.metadata["error_type"] == "permission_denied"


async def test_estado_through_real_router_does_not_require_confirmation(real_router_and_confirmation):
    router, confirmation = real_router_and_confirmation

    result = await router.execute("configurar_inicio_automatico", {"operacion": "estado"})

    assert confirmation.asked is False
    assert result.success is True
