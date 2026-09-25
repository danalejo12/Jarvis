from __future__ import annotations

import sys
import winreg
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path

from app.core.autostart import disable_autostart, enable_autostart, is_autostart_enabled


def default_exe_path() -> str:
    """Mismo criterio real que ya usaba `JarvisWindow._autostart_exe_path`
    (Fase 12 Definitiva) — único punto de verdad ahora, para que la GUI y
    cualquier tool/voz que dispare esto usen exactamente la misma ruta."""
    if getattr(sys, "frozen", False):
        return sys.executable  # empaquetado: JARVIS.exe se lanza solo
    main_py = Path(__file__).resolve().parents[2] / "main.py"
    return f'"{sys.executable}" "{main_py}" --gui'


def default_server_exe_path() -> str:
    """Versión del modo servidor web (Etapa 2 — Second Brain 5.0): el
    dashboard del navegador como experiencia de escritorio reemplaza a la
    ventana de pywebview en el inicio automático con Windows cuando
    `SERVER_AUTOSTART=true` (`settings.server_autostart`)."""
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}" --server'
    main_py = Path(__file__).resolve().parents[2] / "main.py"
    return f'"{sys.executable}" "{main_py}" --server'


class StartupProvider(ABC):
    """Abstrae el mecanismo real de inicio automático del sistema
    operativo — `StartupService` nunca toca `winreg`/el registro
    directamente, para que un futuro provider (otro SO, otro mecanismo)
    no requiera tocar `StartupService` ni nada que dependa de él."""

    @abstractmethod
    def enable(self, exe_path: str) -> None: ...

    @abstractmethod
    def disable(self) -> None: ...

    @abstractmethod
    def is_enabled(self) -> bool: ...


class WindowsStartupProvider(StartupProvider):
    """Envuelve el mecanismo real YA EXISTENTE y YA VERIFICADO
    (`app/core/autostart.py`: `HKCU\\...\\Run`, por-usuario, sin privilegios
    de administrador) — no reescribe esa lógica, solo la expone detrás de
    `StartupProvider`. `root`/`key_path` son inyectables (mismo patrón que
    `autostart.py` ya exponía) para poder testear contra una subclave
    descartable, nunca la clave `Run` real."""

    def __init__(
        self,
        *,
        root: int = winreg.HKEY_CURRENT_USER,
        key_path: str | None = None,
    ) -> None:
        self._kwargs: dict = {"root": root}
        if key_path is not None:
            self._kwargs["key_path"] = key_path

    def enable(self, exe_path: str) -> None:
        enable_autostart(exe_path, **self._kwargs)

    def disable(self) -> None:
        disable_autostart(**self._kwargs)

    def is_enabled(self) -> bool:
        return is_autostart_enabled(**self._kwargs)


@dataclass
class StartupResult:
    """Resultado real de una operación de `StartupService` — `verified`
    viene siempre de releer el registro real después de escribir, nunca
    de asumir que la escritura funcionó (`## STARTUP VERIFICATION`:
    prohibido responder "Listo." si no se verificó de verdad)."""

    success: bool
    enabled: bool
    verified: bool
    message: str

    def to_dict(self) -> dict:
        return {
            "success": self.success,
            "enabled": self.enabled,
            "verified": self.verified,
            "message": self.message,
        }


class StartupService:
    """Único punto de entrada real para "inicio con Windows" (`## STARTUP
    FLOW`): GUI, voz y la tool `configurar_inicio_automatico` pasan todos
    por acá — ninguno llama a `WindowsStartupProvider`/`app.core.autostart`
    directamente. Cada cambio se verifica releyendo el estado REAL
    inmediatamente después de escribirlo; si la verificación no coincide
    con lo pedido, se reporta `STARTUP_CONFIGURATION_FAILED` en vez de
    fingir éxito."""

    def __init__(self, provider: StartupProvider | None = None) -> None:
        self._provider = provider or WindowsStartupProvider()

    def enable_startup(self, exe_path: str | None = None) -> StartupResult:
        try:
            self._provider.enable(exe_path or default_exe_path())
        except OSError as exc:
            return StartupResult(
                success=False, enabled=False, verified=False,
                message=f"STARTUP_CONFIGURATION_FAILED: no se pudo escribir el registro real ({exc}).",
            )
        verificado = self._provider.is_enabled()
        if not verificado:
            return StartupResult(
                success=False, enabled=False, verified=False,
                message="STARTUP_CONFIGURATION_FAILED: se escribió el registro pero la verificación real no lo confirma.",
            )
        return StartupResult(
            success=True, enabled=True, verified=True,
            message="Inicio automático con Windows activado y verificado en el registro real.",
        )

    def disable_startup(self) -> StartupResult:
        try:
            self._provider.disable()
        except OSError as exc:
            return StartupResult(
                success=False, enabled=self._provider.is_enabled(), verified=False,
                message=f"STARTUP_CONFIGURATION_FAILED: no se pudo modificar el registro real ({exc}).",
            )
        verificado = not self._provider.is_enabled()
        if not verificado:
            return StartupResult(
                success=False, enabled=True, verified=False,
                message="STARTUP_CONFIGURATION_FAILED: se intentó desactivar pero el registro real todavía tiene la entrada.",
            )
        return StartupResult(
            success=True, enabled=False, verified=True,
            message="Inicio automático con Windows desactivado y verificado en el registro real.",
        )

    def is_startup_enabled(self) -> bool:
        return self._provider.is_enabled()

    def verify_startup_registration(self) -> bool:
        """Comprueba el estado REAL actual — mismo mecanismo que usan
        `enable_startup`/`disable_startup` para verificarse a sí mismos,
        expuesto también como paso explícito e independiente."""
        return self._provider.is_enabled()
