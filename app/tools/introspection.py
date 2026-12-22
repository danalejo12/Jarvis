from __future__ import annotations

from typing import Any, Callable

from app.interfaces.tool import RiskLevel, Tool, ToolResult

# Nombres reales de tools que, si están registradas, implican una capacidad
# real concreta — nunca una lista de capacidades inventada aparte del
# registro real de tools (Fase Reliability, Self Status / Introspección
# dinámica: "NO utilizar exclusivamente una lista estática dentro del
# prompt... solo declarar capacidades realmente disponibles").
_CAPABILITY_TOOLS = {
    "Gestión de archivos": ("leer_archivo", "escribir_archivo", "listar_carpeta"),
    "Control de aplicaciones/ventanas": ("abrir_aplicacion", "cerrar_aplicacion", "controlar_ventana"),
    "Git": ("git",),
    "Ejecutar tests reales": ("ejecutar_tests",),
    "Ejecutar comandos": ("ejecutar_comando",),
    "Memoria persistente (Obsidian)": ("guardar_nota", "leer_nota", "buscar_notas"),
    "Cerebro visible en Obsidian": ("estado_cerebro", "abrir_cerebro"),
    "Gmail (requiere OAuth)": ("buscar_correo", "gestionar_borrador_correo", "organizar_correo"),
    "Hotmail/Outlook (requiere vinculación)": ("gestionar_correo_outlook",),
    "Documentos Word/Excel/PDF": ("generar_documento", "leer_documento", "editar_documento"),
    "Edición de fotografías": ("editar_imagen",),
    "WhatsApp (requiere teléfono vinculado)": ("consultar_mensajes_whatsapp", "enviar_mensaje_whatsapp"),
    "Automatizaciones programadas": ("crear_automatizacion", "listar_automatizaciones"),
    "Delegar a agentes especializados": ("delegar_tarea",),
    "Ver la pantalla": ("analizar_pantalla",),
    "Inicio automático con Windows": ("configurar_inicio_automatico",),
    "Preguntarte algo antes de continuar": ("preguntar_usuario",),
}


class JarvisStatusTool(Tool):
    """Responde "¿qué puedes hacer?"/"¿cómo estás?" con el estado y las
    capacidades REALES de esta instancia — nunca una lista estática en el
    prompt. Las capacidades se derivan del registro REAL de tools
    (`tool_names`, resuelto en el momento de ejecutar, no al construir la
    tool — así refleja tools habilitadas/deshabilitadas en vivo vía
    `ToolRouter.enable/disable`). `voice_status`/`current_task`/`gui_status`
    son opcionales: en modos sin GUI (`--voice`, texto plano) no aplican, y
    se reporta eso honestamente en vez de inventar un estado."""

    name = "estado_jarvis"
    repeatable_observation = True
    description = (
        "Consulta el estado y las capacidades REALES de JARVIS ahora mismo: "
        "qué herramientas están disponibles de verdad, memoria, "
        "automatización, voz, tarea de agente activa. Usala cuando el "
        "usuario pregunte cómo estás, si estás funcionando, o qué puedes "
        "hacer — nunca respondas esas preguntas de memoria."
    )
    risk_level = RiskLevel.SAFE
    input_schema = {"type": "object", "properties": {}}

    def __init__(
        self,
        tool_names: Callable[[], list[str]],
        *,
        voice_status: Callable[[], bool] | None = None,
        gui_status: Callable[[], bool] | None = None,
        current_task: Callable[[], dict[str, Any] | None] | None = None,
    ) -> None:
        self._tool_names = tool_names
        self._voice_status = voice_status
        self._gui_status = gui_status
        self._current_task = current_task

    async def execute(self, **kwargs: Any) -> ToolResult:
        disponibles = set(self._tool_names())
        capacidades = [
            etiqueta for etiqueta, nombres in _CAPABILITY_TOOLS.items() if disponibles.intersection(nombres)
        ]

        lineas = [
            "Runtime: activo.",
            f"Herramientas registradas: {len(disponibles)}.",
        ]
        if capacidades:
            lineas.append("Capacidades reales disponibles ahora:")
            lineas.extend(f"- {c}" for c in sorted(capacidades))
        else:
            lineas.append("Sin capacidades adicionales registradas más allá del chat.")

        lineas.append(
            f"Voz: {'disponible' if self._voice_status() else 'no configurada'}."
            if self._voice_status is not None
            else "Voz: no aplica en este modo."
        )
        lineas.append(
            f"Interfaz gráfica: {'conectada' if self._gui_status() else 'no disponible'}."
            if self._gui_status is not None
            else "Interfaz gráfica: no aplica en este modo."
        )

        if self._current_task is not None:
            tarea = self._current_task()
            if tarea is None:
                lineas.append("Tarea de agente: ninguna en curso.")
            else:
                lineas.append(
                    f"Tarea de agente en curso: {tarea.get('description')!r} — estado real: {tarea.get('status')}."
                )
        else:
            lineas.append("Tarea de agente: no aplica en este modo.")

        return ToolResult(success=True, output="\n".join(lineas))
