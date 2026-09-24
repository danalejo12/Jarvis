from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from typing import Any

from app.vision.ui_tree import UIInspectionError, UIInspector, WindowSnapshot

UI_ACTIONS = ("click", "escribir", "seleccionar", "alternar")

# Tras actuar, la interfaz tarda en reaccionar (se abre un diálogo, cambia
# de página). Se espera esto antes de observar el resultado.
_SETTLE_SECONDS = 0.8
_MAX_CANDIDATES_IN_ERROR = 5


class UIActionError(Exception):
    """La acción no se pudo hacer: control no encontrado, ambiguo,
    deshabilitado, campo de contraseña o fallo de UI Automation. El mensaje
    dice cuál, y cuando hay varios candidatos, los lista para elegir."""


@dataclass(frozen=True)
class ActionOutcome:
    description: str
    # Observación de la ventana activa DESPUÉS de actuar: el agente la
    # compara con lo que esperaba para verificar que la acción funcionó.
    after: WindowSnapshot


class UIController(UIInspector):
    """Además de leer (`UIInspector`), actúa sobre un control de una ventana
    vía pywinauto: clic, escribir, seleccionar o alternar. Usa el mismo hilo
    COM único que la lectura.

    Busca el control por nombre (exacto primero, después contiene) y
    opcionalmente por tipo. Nunca adivina: si hay varios candidatos igual de
    buenos, falla y los lista. Nunca actúa sobre campos de contraseña.

    Para el clic prefiere `invoke()` (patrón Invoke de UI Automation: no
    mueve el mouse y funciona aunque la ventana esté tapada) y solo si el
    control no lo soporta usa `click_input()`, que sí mueve el mouse real.
    """

    async def act(
        self,
        action: str,
        control: str,
        *,
        window: str | None = None,
        control_type: str | None = None,
        text: str | None = None,
    ) -> ActionOutcome:
        if action not in UI_ACTIONS:
            raise UIActionError(f"Acción desconocida '{action}'. Usa: {', '.join(UI_ACTIONS)}.")
        if action == "escribir" and text is None:
            raise UIActionError("La acción 'escribir' necesita 'texto'.")
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(
            self._executor, self._act_sync, action, control, window, control_type, text
        )

    def _act_sync(
        self, action: str, control: str, window: str | None, control_type: str | None, text: str | None
    ) -> ActionOutcome:
        ventana = self._find_window(window)
        objetivo = self._find_control(ventana, control, control_type)
        info = objetivo.element_info
        etiqueta = f"[{info.control_type}] '{info.name}'"

        try:
            if action == "click":
                self._click(objetivo)
            elif action == "escribir":
                self._write(objetivo, text or "")
            elif action == "seleccionar":
                objetivo.select()
            else:
                objetivo.toggle()
        except UIActionError:
            raise
        except Exception as exc:  # noqa: BLE001 — errores COM/patrón no soportado
            raise UIActionError(f"No se pudo hacer '{action}' sobre {etiqueta}: {exc}") from exc

        time.sleep(_SETTLE_SECONDS)
        # Se observa la ventana ACTIVA, no la original: si la acción abrió un
        # diálogo, lo que importa verificar es ese diálogo.
        try:
            despues = self._inspect_sync(None)
        except UIInspectionError:
            despues = WindowSnapshot(title="(no se pudo leer la ventana activa)", elements=[], truncated=False)
        return ActionOutcome(description=f"'{action}' sobre {etiqueta}", after=despues)

    @staticmethod
    def _find_control(ventana: Any, nombre: str, control_type: str | None) -> Any:
        buscado = nombre.strip().lower()
        if not buscado:
            raise UIActionError("Falta el nombre del control.")
        tipo = (control_type or "").strip().lower()

        exactos, parciales = [], []
        for control in ventana.descendants():
            try:
                info = control.element_info
                if tipo and (info.control_type or "").lower() != tipo:
                    continue
                nombre_control = (info.name or "").strip().lower()
                if not nombre_control or not info.visible:
                    continue
                if nombre_control == buscado:
                    exactos.append(control)
                elif buscado in nombre_control:
                    parciales.append(control)
            except Exception:  # noqa: BLE001 — control que desaparece mientras se busca
                continue

        candidatos = exactos or parciales
        if not candidatos:
            raise UIActionError(
                f"No hay ningún control visible llamado '{nombre}' en '{ventana.window_text()}'. "
                "Usa leer_interfaz para ver los nombres exactos."
            )
        if len(candidatos) > 1:
            lista = "; ".join(
                f"[{c.element_info.control_type}] '{c.element_info.name}'"
                for c in candidatos[:_MAX_CANDIDATES_IN_ERROR]
            )
            raise UIActionError(
                f"'{nombre}' coincide con {len(candidatos)} controles ({lista}). "
                "Usa el nombre exacto o indica 'tipo'."
            )

        objetivo = candidatos[0]
        if _is_password(objetivo):
            raise UIActionError("JARVIS no interactúa con campos de contraseña.")
        if not objetivo.is_enabled():
            raise UIActionError(f"El control '{objetivo.element_info.name}' está deshabilitado.")
        return objetivo

    @staticmethod
    def _click(control: Any) -> None:
        try:
            control.invoke()
        except Exception:  # noqa: BLE001 — el control no soporta el patrón Invoke
            control.click_input()

    @staticmethod
    def _write(control: Any, texto: str) -> None:
        if hasattr(control, "set_edit_text"):
            control.set_edit_text(texto)
            return
        # Controles sin patrón Value: se escribe como teclado. Las llaves y
        # los modificadores de pywinauto (+ ^ % ~ ( )) se escapan para que
        # el texto llegue literal.
        escapado = "".join(f"{{{c}}}" if c in "+^%~(){}[]" else c for c in texto)
        control.set_focus()
        control.type_keys(escapado, with_spaces=True, with_newlines=False)


def _is_password(control: Any) -> bool:
    try:
        return bool(control.element_info.element.CurrentIsPassword)
    except Exception:  # noqa: BLE001 — si no se puede saber, se asume que no
        return False
