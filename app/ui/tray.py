from __future__ import annotations

from typing import Callable

import pystray
from PIL import Image, ImageDraw

from app.core.logging_setup import get_logger

log = get_logger("ui.tray")


def _build_icon_image() -> Image.Image:
    """Genera el ícono de la bandeja en memoria (círculo cian sobre fondo
    oscuro, mismo lenguaje visual que el núcleo de la GUI) — evita agregar
    un archivo binario .ico al repo cuando Pillow ya es una dependencia."""
    size = 64
    image = Image.new("RGBA", (size, size), (5, 7, 11, 0))
    draw = ImageDraw.Draw(image)
    margin = 6
    draw.ellipse((margin, margin, size - margin, size - margin), fill=(6, 20, 26, 255), outline=(0, 224, 255, 255), width=4)
    inner = size // 4
    draw.ellipse((inner, inner, size - inner, size - inner), fill=(0, 224, 255, 255))
    return image


class JarvisTray:
    """Ícono de bandeja del sistema (Fase E: Desktop Access) — menú
    completo de acceso rápido, salida limpia. Se construye con callbacks
    inyectados (todos ya pasan por `ApplicationController` del lado de
    `JarvisWindow`, este módulo no conoce `JarvisCore`/`AgentRuntime`/
    `ToolRouter` ni nada del backend real) — mismo principio de inversión
    de dependencias que el resto del proyecto.

    `is_task_active`/`is_listening` son callables (no valores fijos):
    pystray los reevalúa cada vez que el menú se abre, así que "Pausar/
    Detener tarea" y el check de "Escuchando" siempre reflejan el estado
    real, no una foto vieja de cuando se armó el menú.
    """

    def __init__(
        self,
        on_open: Callable[[], None],
        on_new_chat: Callable[[], None],
        on_start_agent_task: Callable[[], None],
        on_cancel_task: Callable[[], None],
        is_task_active: Callable[[], bool],
        on_toggle_listen: Callable[[], None],
        is_listening: Callable[[], bool],
        on_show_status: Callable[[], None],
        on_open_settings: Callable[[], None],
        on_restart: Callable[[], None],
        on_exit: Callable[[], None],
    ) -> None:
        self._on_open = on_open
        self._on_new_chat = on_new_chat
        self._on_start_agent_task = on_start_agent_task
        self._on_cancel_task = on_cancel_task
        self._is_task_active = is_task_active
        self._on_toggle_listen = on_toggle_listen
        self._is_listening = is_listening
        self._on_show_status = on_show_status
        self._on_open_settings = on_open_settings
        self._on_restart = on_restart
        self._on_exit = on_exit
        self._icon = pystray.Icon(
            "jarvis",
            icon=_build_icon_image(),
            title="JARVIS",
            menu=pystray.Menu(
                pystray.MenuItem("Abrir JARVIS", self._handle_open, default=True),
                pystray.MenuItem("Nueva conversación", self._handle_new_chat),
                pystray.MenuItem("Iniciar tarea de agente", self._handle_start_agent_task),
                pystray.MenuItem(
                    "Pausar / detener tarea",
                    self._handle_cancel_task,
                    enabled=lambda item: self._is_task_active(),
                ),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem(
                    "Voz",
                    pystray.Menu(
                        pystray.MenuItem(
                            "Escuchando",
                            self._handle_toggle_listen,
                            checked=lambda item: self._is_listening(),
                        ),
                    ),
                ),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem("Estado del sistema", self._handle_show_status),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem("Configuración", self._handle_open_settings),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem("Reiniciar", self._handle_restart),
                pystray.MenuItem("Salir", self._handle_exit),
            ),
        )

    # pystray llama a los items del menú con (icon, item) — se descartan acá
    # para que los callbacks inyectados puedan ser funciones simples sin
    # tener que conocer nada de pystray.
    def _handle_open(self, icon=None, item=None) -> None:
        self._on_open()

    def _handle_new_chat(self, icon=None, item=None) -> None:
        self._on_new_chat()

    def _handle_start_agent_task(self, icon=None, item=None) -> None:
        self._on_start_agent_task()

    def _handle_cancel_task(self, icon=None, item=None) -> None:
        self._on_cancel_task()

    def _handle_toggle_listen(self, icon=None, item=None) -> None:
        self._on_toggle_listen()

    def _handle_show_status(self, icon=None, item=None) -> None:
        self._on_show_status()

    def _handle_open_settings(self, icon=None, item=None) -> None:
        self._on_open_settings()

    def _handle_restart(self, icon=None, item=None) -> None:
        self._on_restart()

    def _handle_exit(self, icon=None, item=None) -> None:
        self._on_exit()

    def run_detached(self) -> None:
        """Arranca el ícono en su propio hilo — no bloquea el caller."""
        self._icon.run_detached()

    def notify(self, message: str, title: str = "JARVIS") -> None:
        try:
            self._icon.notify(message, title)
        except Exception:
            log.debug("No se pudo mostrar la notificación de bandeja", exc_info=True)

    def stop(self) -> None:
        self._icon.stop()
