from __future__ import annotations

from typing import Any

from app.interfaces.tool import RiskLevel, Tool, ToolResult
from app.security.secrets import SecretScanner
from app.vision.ui_actions import UI_ACTIONS, UIController
from app.vision.ui_tree import WindowSnapshot

_MAX_AFTER_LINES = 40


class UIActionTool(Tool):
    """Actúa sobre un control de una ventana (clic, escribir, seleccionar,
    alternar) y devuelve cómo quedó la pantalla después — la mitad
    "actuar → observar" del ciclo del ComputerAgent. La verificación
    (¿pasó lo que esperaba?) la hace quien la llama comparando con esa
    observación; la tool no asume que funcionó.

    Riesgo HIGH siempre: un clic puede enviar un correo o borrar algo, y
    desde acá no hay forma de saber qué hace un botón. Cada acción pide
    confirmación, con la ventana, el control y el texto exactos.
    """

    name = "accion_interfaz"
    description = (
        "Hace clic, escribe, selecciona o alterna un control de una ventana de Windows, "
        "buscándolo por su nombre (el que muestra leer_interfaz), y devuelve cómo quedó la "
        "ventana activa después. Antes, usa leer_interfaz para conocer los nombres exactos; "
        "después, verifica en la observación devuelta que pasó lo esperado. No sirve para "
        "campos de contraseña."
    )
    risk_level = RiskLevel.HIGH
    input_schema = {
        "type": "object",
        "properties": {
            "accion": {"type": "string", "enum": list(UI_ACTIONS)},
            "control": {"type": "string", "description": "Nombre del control, como lo muestra leer_interfaz."},
            "ventana": {
                "type": "string",
                "description": "Título completo o parcial de la ventana. Omitir para la ventana activa.",
            },
            "tipo": {
                "type": "string",
                "description": "Tipo de control para desambiguar (Button, Edit, ListItem, CheckBox, TabItem...).",
            },
            "texto": {"type": "string", "description": "Texto a escribir (solo para 'escribir')."},
        },
        "required": ["accion", "control"],
    }

    def __init__(self, controller: UIController, scanner: SecretScanner | None = None) -> None:
        self._controller = controller
        self._scanner = scanner or SecretScanner()

    def confirmation_details(self, parameters: dict[str, Any]) -> str:
        lineas = [
            f"Acción: {parameters.get('accion', '')}",
            f"Control: {parameters.get('control', '')}"
            + (f" ({parameters['tipo']})" if parameters.get("tipo") else ""),
            f"Ventana: {parameters.get('ventana') or '(la ventana activa)'}",
        ]
        if parameters.get("accion") == "escribir":
            lineas.append(f"Texto: {parameters.get('texto', '')}")
        return "\n".join(lineas)

    async def execute(self, **kwargs: Any) -> ToolResult:
        try:
            resultado = await self._controller.act(
                kwargs["accion"],
                kwargs["control"],
                window=kwargs.get("ventana") or None,
                control_type=kwargs.get("tipo") or None,
                text=kwargs.get("texto"),
            )
        except Exception as exc:  # noqa: BLE001 — UIActionError/UIInspectionError traen el motivo
            return ToolResult(success=False, error=str(exc))

        observacion = _describe(resultado.after)
        if self._scanner.contains_secret(observacion):
            observacion = "(la ventana resultante contiene información sensible y no se muestra)"
        return ToolResult(
            success=True,
            output=f"Hecho: {resultado.description}.\nDespués de la acción:\n{observacion}",
        )


def _describe(snapshot: WindowSnapshot) -> str:
    lineas = [f"Ventana activa: {snapshot.title}"]
    visibles = [
        e for e in snapshot.elements if e.name and e.rect[2] > e.rect[0] and e.rect[3] > e.rect[1]
    ]
    for e in visibles[:_MAX_AFTER_LINES]:
        lineas.append(f"{'  ' * (e.depth - 1)}[{e.control_type}] {e.name}")
    if len(visibles) > _MAX_AFTER_LINES or snapshot.truncated:
        lineas.append("(más controles: usa leer_interfaz para verlos todos)")
    return "\n".join(lineas)
