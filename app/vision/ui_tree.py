from __future__ import annotations

import asyncio
import re
import warnings
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any


class UIInspectionError(Exception):
    """No se pudo leer la interfaz: falta pywinauto, no hay ventana que
    coincida o UI Automation falló. El mensaje dice cuál."""


@dataclass(frozen=True)
class UIElement:
    control_type: str
    name: str
    automation_id: str
    # (left, top, right, bottom) en píxeles de pantalla.
    rect: tuple[int, int, int, int]
    depth: int

    @property
    def center(self) -> tuple[int, int]:
        left, top, right, bottom = self.rect
        return ((left + right) // 2, (top + bottom) // 2)


@dataclass(frozen=True)
class WindowSnapshot:
    title: str
    elements: list[UIElement]
    truncated: bool


class UIInspector:
    """Lee el árbol de accesibilidad (UI Automation de Windows) de una
    ventana con pywinauto (github.com/pywinauto/pywinauto, BSD): botones,
    campos, menús y textos con su posición en pantalla. Es más fiable que
    OCR para saber qué hay en una app de escritorio, y las coordenadas son
    las que después necesita un agente para hacer clic.

    Todas las llamadas COM van por un único hilo propio: UI Automation
    queda ligado al hilo que lo inicializa, y el pool por defecto de asyncio
    reparte el trabajo entre hilos distintos.
    """

    def __init__(self, max_elements: int = 150, max_depth: int = 8) -> None:
        self._max_elements = max_elements
        self._max_depth = max_depth
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="uia")

    async def inspect(self, title: str | None = None) -> WindowSnapshot:
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(self._executor, self._inspect_sync, title)

    def _inspect_sync(self, title: str | None) -> WindowSnapshot:
        ventana = self._find_window(title)
        elementos: list[UIElement] = []
        truncado = False
        # Recorrido en anchura: con el límite de elementos, mejor cubrir
        # toda la estructura de arriba que perderse en una sola rama. Se
        # recorre `element_info` y no los wrappers de pywinauto: crear un
        # wrapper por control hace el doble de llamadas COM (medido: ~10 s vs
        # ~4 s para 136 controles de Configuración).
        pendientes: list[tuple[Any, int]] = [(hijo, 1) for hijo in ventana.element_info.children()]
        while pendientes:
            info, profundidad = pendientes.pop(0)
            if len(elementos) >= self._max_elements:
                truncado = True
                break
            try:
                if not info.visible:
                    continue
                r = info.rectangle
                elementos.append(
                    UIElement(
                        control_type=info.control_type or "",
                        name=(info.name or "").strip(),
                        automation_id=info.automation_id or "",
                        rect=(r.left, r.top, r.right, r.bottom),
                        depth=profundidad,
                    )
                )
                if profundidad < self._max_depth:
                    pendientes.extend((hijo, profundidad + 1) for hijo in info.children())
            except Exception:  # noqa: BLE001 — un control que desaparece a mitad del recorrido no aborta todo
                continue
        return WindowSnapshot(title=ventana.window_text(), elements=elementos, truncated=truncado)

    @staticmethod
    def _find_window(title: str | None) -> Any:
        try:
            with warnings.catch_warnings():
                # pywinauto avisa por el modelo de hilos COM al importarse.
                warnings.simplefilter("ignore")
                from pywinauto import Desktop
        except ImportError as exc:
            raise UIInspectionError(
                "Falta pywinauto para leer la interfaz. Instalalo con: pip install -e \".[vision]\""
            ) from exc

        escritorio = Desktop(backend="uia")
        try:
            if title:
                patron = re.compile(re.escape(title), re.IGNORECASE)
                for ventana in escritorio.windows():
                    if patron.search(ventana.window_text() or ""):
                        return ventana
                raise UIInspectionError(f"No se encontró ninguna ventana con título '{title}'.")
            import win32gui

            handle = win32gui.GetForegroundWindow()
            if not handle:
                raise UIInspectionError("No hay ninguna ventana activa.")
            return escritorio.window(handle=handle).wrapper_object()
        except UIInspectionError:
            raise
        except Exception as exc:  # noqa: BLE001 — errores COM de UI Automation
            raise UIInspectionError(f"UI Automation no pudo leer la ventana: {exc}") from exc
