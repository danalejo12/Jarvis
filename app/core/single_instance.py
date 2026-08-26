from __future__ import annotations

import socket
import threading
from typing import Callable

from app.core.logging_setup import get_logger

log = get_logger("single_instance")

_HOST = "127.0.0.1"


class SingleInstanceGuard:
    """Mecanismo de instancia única (Fase E: Desktop Access) — un socket TCP
    en loopback hace de doble función: intentar bindearlo ES el chequeo de
    "¿ya hay una instancia corriendo?" (si el puerto ya está tomado, la hay)
    y, una vez adquirido, escuchar en él es el canal por el que una segunda
    instancia le pide a la primera que se muestre. No hace falta un mutex
    aparte para lo mismo.

    En Windows, `bind()` NO garantiza exclusividad por sí solo (dos procesos
    pueden bindear el mismo puerto salvo que se pida `SO_EXCLUSIVEADDUSE`
    explícitamente) — sin ese flag, este mecanismo sería poco confiable en
    Windows específicamente, así que se activa siempre que el socket lo
    soporte.
    """

    def __init__(self, port: int, on_activation_requested: Callable[[], None] | None = None) -> None:
        self._port = port
        # Público y reasignable (mismo patrón de hook que el resto del
        # proyecto, ej. `ApplicationController.on_show_window`): el guard se
        # crea temprano en `main()` (antes de que exista un
        # `ApplicationController` real), y quien lo construye conecta el
        # callback real después, una vez armado `_run_gui`.
        self.on_activation_requested = on_activation_requested
        self._server: socket.socket | None = None
        self._thread: threading.Thread | None = None

    def acquire(self) -> bool:
        """Intenta convertirse en la instancia primaria. `True` si lo logró
        (nadie más tenía el puerto) — arranca el hilo que escucha pedidos de
        activación de futuros lanzamientos. `False` si ya hay una instancia
        corriendo (el caller debe usar `notify_running_instance()` en vez de
        arrancar una segunda GUI)."""
        server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            server.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            server.bind((_HOST, self._port))
        except OSError:
            server.close()
            return False
        server.listen(4)
        self._server = server
        self._thread = threading.Thread(target=self._serve_forever, daemon=True, name="jarvis-single-instance")
        self._thread.start()
        return True

    def _serve_forever(self) -> None:
        while True:
            # Se relee `self._server` en cada vuelta (en vez de una sola
            # vez antes del loop): si `release()` corrió entre una conexión
            # aceptada y la siguiente vuelta (no durante un accept()
            # bloqueado), esta era la única forma de enterarse — sin esto,
            # la vuelta siguiente llamaba accept() sobre None.
            server = self._server
            if server is None:
                return
            try:
                conn, _addr = server.accept()
            except OSError:
                return  # el socket se cerró (release()) — termina el hilo
            try:
                conn.recv(64)  # el contenido no importa: la conexión ES la señal
            except OSError:
                pass
            finally:
                conn.close()
            if self.on_activation_requested is not None:
                try:
                    self.on_activation_requested()
                except Exception:
                    log.exception("Error activando la ventana desde una segunda instancia.")

    def notify_running_instance(self) -> bool:
        """Llamado por un segundo lanzamiento tras ver que `acquire()`
        devolvió `False`: le avisa a la instancia primaria que se muestre.
        `True` si logró conectarse (había una instancia real escuchando)."""
        try:
            with socket.create_connection((_HOST, self._port), timeout=1.5) as sock:
                sock.sendall(b"show")
            return True
        except OSError:
            return False

    def release(self) -> None:
        if self._server is not None:
            try:
                self._server.close()
            except OSError:
                pass
            self._server = None
