from __future__ import annotations

import os
import platform
import shutil
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any

_IS_WINDOWS = platform.system() == "Windows"


@dataclass(frozen=True)
class SystemInfo:
    platform: str
    platform_release: str
    platform_version: str
    architecture: str
    processor: str
    ram_total_gb: float
    python_version: str
    hostname: str


@dataclass(frozen=True)
class AppInfo:
    name: str
    pid: int | None = None
    title: str = ""


class PlatformAdapter(ABC):
    """Interfaz abstracta para operaciones dependientes del SO.

    Permite que JARVIS funcione en Windows con soporte nativo completo
    y en otros sistemas con implementaciones parciales (stub).
    """

    @abstractmethod
    def get_system_info(self) -> SystemInfo:
        ...

    @abstractmethod
    def list_running_apps(self) -> list[AppInfo]:
        ...

    @abstractmethod
    def open_app(self, app_name: str) -> str:
        ...

    @abstractmethod
    def close_app(self, app_name: str) -> str:
        ...

    @abstractmethod
    def list_windows(self) -> list[dict[str, str]]:
        ...

    @abstractmethod
    def control_window(self, action: str, title: str) -> str:
        ...

    @abstractmethod
    def install_autostart(self, exe_path: str) -> None:
        ...

    @abstractmethod
    def uninstall_autostart(self) -> None:
        ...

    @abstractmethod
    def is_autostart_enabled(self) -> bool:
        ...

    @abstractmethod
    def speak(self, text: str, voice: str) -> None:
        ...

    @abstractmethod
    def transcribe_file(self, audio_path: str, model: str, language: str) -> str:
        ...


class WindowsAdapter(PlatformAdapter):
    """Implementación completa para Windows con soporte nativo."""

    def get_system_info(self) -> SystemInfo:
        import psutil
        mem = psutil.virtual_memory()
        return SystemInfo(
            platform="Windows",
            platform_release=platform.release(),
            platform_version=platform.version(),
            architecture=platform.architecture()[0],
            processor=platform.processor() or "desconocido",
            ram_total_gb=round(mem.total / (1024 ** 3), 2),
            python_version=platform.python_version(),
            hostname=platform.node(),
        )

    def list_running_apps(self) -> list[AppInfo]:
        import pygetwindow as gw
        windows = gw.getAllWindows()
        return [
            AppInfo(name=w.title.split(" - ")[-1] if " - " in w.title else w.title, title=w.title)
            for w in windows
            if w.title.strip()
        ]

    def open_app(self, app_name: str) -> str:
        import pygetwindow as gw
        app_map = {
            "chrome": "chrome.exe",
            "firefox": "firefox.exe",
            "edge": "msedge.exe",
            "notepad": "notepad.exe",
            "explorer": "explorer.exe",
        }
        exe = app_map.get(app_name.lower(), app_name)
        os.startfile(exe)
        return f"Aplicación '{exe}' iniciada."

    def close_app(self, app_name: str) -> str:
        import pygetwindow as gw
        windows = gw.getWindowsWithTitle(app_name)
        if not windows:
            return f"No se encontró ventana con '{app_name}'."
        windows[0].close()
        return f"Ventana '{windows[0].title}' cerrada."

    def list_windows(self) -> list[dict[str, str]]:
        import pygetwindow as gw
        return [
            {"title": w.title, "size": f"{w.width}x{w.height}", "position": f"{w.left},{w.top}"}
            for w in gw.getAllWindows()
            if w.title.strip()
        ]

    def control_window(self, action: str, title: str) -> str:
        import pygetwindow as gw
        windows = gw.getWindowsWithTitle(title)
        if not windows:
            return f"No se encontró ventana con '{title}'."
        win = windows[0]
        actions = {
            "maximizar": lambda: win.maximize(),
            "minimizar": lambda: win.minimize(),
            "restaurar": lambda: win.restore(),
            "cerrar": lambda: win.close(),
        }
        if action not in actions:
            return f"Acción no reconocida: '{action}'."
        actions[action]()
        return f"Ventana '{win.title}': {action}."

    def install_autostart(self, exe_path: str) -> None:
        import winreg
        key = winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Run",
            0,
            winreg.KEY_SET_VALUE,
        )
        winreg.SetValueEx(key, "JARVIS", 0, winreg.REG_SZ, f'"{exe_path}" --start-minimized')
        winreg.CloseKey(key)

    def uninstall_autostart(self) -> None:
        import winreg
        key = winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Run",
            0,
            winreg.KEY_SET_VALUE,
        )
        try:
            winreg.DeleteValue(key, "JARVIS")
        except FileNotFoundError:
            pass
        winreg.CloseKey(key)

    def is_autostart_enabled(self) -> bool:
        import winreg
        key = winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Run",
            0,
            winreg.KEY_READ,
        )
        try:
            winreg.QueryValueEx(key, "JARVIS")
            return True
        except FileNotFoundError:
            return False
        finally:
            winreg.CloseKey(key)

    def speak(self, text: str, voice: str) -> None:
        import pyttsx3
        engine = pyttsx3.init()
        engine.setProperty("rate", 150)
        voices = engine.getProperty("voices")
        for v in voices:
            if voice.lower() in v.id.lower():
                engine.setProperty("voice", v.id)
                break
        engine.say(text)
        engine.runAndWait()

    def transcribe_file(self, audio_path: str, model: str, language: str) -> str:
        from faster_whisper import WhisperModel
        whisper = WhisperModel(model)
        segments, _ = whisper.transcribe(audio_path, language=language)
        return " ".join(s.text.strip() for s in segments)


class StubAdapter(PlatformAdapter):
    """Implementación parcial para sistemas no-Windows (macOS/Linux).

    Solo operaiones básicas de archivos y procesos. Las operaciones
    de ventana y autostart no están soportadas.
    """

    def get_system_info(self) -> SystemInfo:
        import psutil
        mem = psutil.virtual_memory()
        return SystemInfo(
            platform=platform.system(),
            platform_release=platform.release(),
            platform_version=platform.version(),
            architecture=platform.architecture()[0],
            processor=platform.processor() or "desconocido",
            ram_total_gb=round(mem.total / (1024 ** 3), 2),
            python_version=platform.python_version(),
            hostname=platform.node(),
        )

    def list_running_apps(self) -> list[AppInfo]:
        return []

    def open_app(self, app_name: str) -> str:
        path = shutil.which(app_name)
        if path:
            os.startfile(path)
            return f"Aplicación '{app_name}' iniciada."
        return f"No se encontró '{app_name}' en el PATH."

    def close_app(self, app_name: str) -> str:
        return f"Cierre de '{app_name}' no soportado en esta plataforma."

    def list_windows(self) -> list[dict[str, str]]:
        return []

    def control_window(self, action: str, title: str) -> str:
        return "Control de ventanas no soportado en esta plataforma."

    def install_autostart(self, exe_path: str) -> None:
        raise NotImplementedError("Autostart no soportado fuera de Windows.")

    def uninstall_autostart(self) -> None:
        raise NotImplementedError("Autostart no soportado fuera de Windows.")

    def is_autostart_enabled(self) -> bool:
        return False

    def speak(self, text: str, voice: str) -> None:
        log.warning("[Platform] TTS no soportado fuera de Windows.")

    def transcribe_file(self, audio_path: str, model: str, language: str) -> str:
        raise NotImplementedError("STT no soportado fuera de Windows.")


def get_platform_adapter() -> PlatformAdapter:
    """Factory: devuelve el adapter nativo (Windows) o stub (otros SO)."""
    if _IS_WINDOWS:
        return WindowsAdapter()
    return StubAdapter()
