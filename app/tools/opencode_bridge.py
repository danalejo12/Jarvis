"""Tool de JARVIS para invocar opencode como trabajador autónomo.

Permite al LLM de JARVIS delegar tareas de ingeniería de software a opencode,
que tiene acceso ilimitado a tokens y puede trabajar de forma autónoma.

La tool soporta:
- Iniciar sesiones autónomas en cualquier carpeta
- Ver estado de sesiones activas
- Cancelar sesiones
- Leer logs de sesiones
- Listar sesiones recientes
"""
from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from app.interfaces.tool import RiskLevel, Tool, ToolResult
from app.opencode.manager import OpenCodeManager


class OpenCodeStartTool(Tool):
    """Inicia una sesión autónoma de opencode en un proyecto.

    Le da instrucciones a opencode para que trabaje de forma independiente
    en una tarea específica. opencode tiene acceso a tokens ilimitados y
    puede ejecutar comandos, modificar archivos y ejecutar tests.
    """

    name = "opencode_iniciar"
    description = (
        "Inicia opencode para trabajar autónomamente en un proyecto, en "
        "segundo plano — no bloquea la conversación. Le das la ruta del "
        "proyecto y la tarea a realizar; usa 'opencode_estado' más tarde "
        "para ver el progreso, o esperá el aviso automático cuando termine."
    )
    # HIGH, no MEDIUM: opencode corre con --auto (aprueba solo cualquier
    # permiso que el proyecto no niegue explícitamente) y edición + bash sin
    # supervisión durante horas — el mismo criterio que ya usa el resto del
    # código para "acceso completo, sin vuelta atrás" (ver `confirmation_details`).
    risk_level = RiskLevel.HIGH
    input_schema = {
        "type": "object",
        "properties": {
            "ruta_proyecto": {
                "type": "string",
                "description": "Ruta absoluta al directorio del proyecto.",
            },
            "tarea": {
                "type": "string",
                "description": (
                    "Instrucción detallada de lo que opencode debe hacer. "
                    "Sé específico: incluye qué archivos modificar, qué tests correr, "
                    "qué features implementar, etc."
                ),
            },
            "tags": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Etiquetas opcionales para categorizar la sesión.",
            },
        },
        "required": ["ruta_proyecto", "tarea"],
    }

    def __init__(self, manager: OpenCodeManager) -> None:
        self._manager = manager

    def confirmation_details(self, parameters: dict[str, Any]) -> str:
        ruta = parameters.get("ruta_proyecto", "")
        tarea = parameters.get("tarea", "")
        return (
            "Programa: opencode (trabajador autónomo)\n"
            f"Proyecto: {ruta}\n"
            f"Tarea: {tarea[:200]}{'...' if len(tarea) > 200 else ''}\n"
            "Riesgo: opencode tendrá acceso completo al proyecto"
        )

    async def execute(self, **kwargs: Any) -> ToolResult:
        ruta = kwargs["ruta_proyecto"]
        tarea = kwargs["tarea"]
        tags = kwargs.get("tags", [])

        project = Path(ruta)
        if not project.exists():
            return ToolResult(success=False, error=f"La ruta no existe: {ruta}")
        if not project.is_dir():
            return ToolResult(success=False, error=f"La ruta no es un directorio: {ruta}")

        session = self._manager.create_session(ruta, tarea, tags)
        # `start_session` (no `_sync`): una tarea "de horas" no puede
        # bloquear el turno de conversación entero esperando a que termine
        # — JARVIS se congelaría (voz, GUI, cualquier otro mensaje) hasta
        # que opencode devolviera el control. El resultado real se conoce
        # después vía `opencode_estado`/`opencode_log`, o por el aviso
        # automático que dispara `OpenCodeManager` al terminar.
        started = self._manager.start_session(session.session_id, asyncio.get_running_loop())

        if not started:
            return ToolResult(
                success=False,
                error=f"No se pudo iniciar opencode: {session.error}",
            )

        return ToolResult(
            success=True,
            output=(
                f"Sesión opencode iniciada en segundo plano: {session.session_id}\n"
                f"Proyecto: {ruta}\n"
                "Trabajando de forma autónoma — te aviso apenas termine. "
                "Mientras tanto podés seguir usando JARVIS con normalidad, "
                "o consultar el progreso con 'opencode_estado'."
            ),
        )


class OpenCodeStatusTool(Tool):
    """Consulta el estado de las sesiones de opencode."""

    name = "opencode_estado"
    repeatable_observation = True
    description = "Muestra el estado de las sesiones de opencode (activas, completadas, fallidas)."
    risk_level = RiskLevel.SAFE
    input_schema = {
        "type": "object",
        "properties": {
            "session_id": {
                "type": "string",
                "description": "ID específico de sesión para consultar (opcional).",
            },
            "ver_log": {
                "type": "boolean",
                "description": "Si es true, incluye las últimas líneas del log.",
            },
        },
    }

    def __init__(self, manager: OpenCodeManager) -> None:
        self._manager = manager

    async def execute(self, **kwargs: Any) -> ToolResult:
        session_id = kwargs.get("session_id")
        ver_log = kwargs.get("ver_log", False)

        if session_id:
            session = self._manager.get_session(session_id)
            if session is None:
                return ToolResult(success=False, error=f"Sesión no encontrada: {session_id}")
            output = self._format_session(session)
            if ver_log:
                log_tail = self._manager.get_session_log(session_id, tail=50)
                if log_tail:
                    output += f"\n\n--- Log reciente ---\n{log_tail}"
            return ToolResult(success=True, output=output)

        running = self._manager.get_running_sessions()
        recent = self._manager.list_sessions()[:10]

        lines = ["=== Sesiones opencode ===\n"]
        if running:
            lines.append(f"En ejecución: {len(running)}")
            for s in running:
                lines.append(f"  • {s.session_id}: {s.task[:80]}...")
        else:
            lines.append("No hay sesiones en ejecución.")

        if recent:
            lines.append(f"\nÚltimas {len(recent)} sesiones:")
            for s in recent:
                lines.append(f"  • [{s.status.value}] {s.session_id}: {s.task[:60]}...")

        return ToolResult(success=True, output="\n".join(lines))

    def _format_session(self, session: Any) -> str:
        lines = [
            f"Sesión: {session.session_id}",
            f"Estado: {session.status.value}",
            f"Proyecto: {session.project_path}",
            f"Tarea: {session.task}",
            f"Creada: {session.created_at}",
        ]
        if session.started_at:
            lines.append(f"Iniciada: {session.started_at}")
        if session.completed_at:
            lines.append(f"Completada: {session.completed_at}")
        if session.error:
            lines.append(f"Error: {session.error}")
        if session.exit_code is not None:
            lines.append(f"Exit code: {session.exit_code}")
        return "\n".join(lines)


class OpenCodeCancelTool(Tool):
    """Cancela una sesión de opencode en ejecución."""

    name = "opencode_cancelar"
    description = "Cancela una sesión de opencode que está corriendo."
    risk_level = RiskLevel.LOW
    input_schema = {
        "type": "object",
        "properties": {
            "session_id": {
                "type": "string",
                "description": "ID de la sesión a cancelar.",
            },
        },
        "required": ["session_id"],
    }

    def __init__(self, manager: OpenCodeManager) -> None:
        self._manager = manager

    async def execute(self, **kwargs: Any) -> ToolResult:
        session_id = kwargs["session_id"]
        cancelled = self._manager.cancel_session(session_id)
        if cancelled:
            return ToolResult(success=True, output=f"Sesión {session_id} cancelada.")
        return ToolResult(success=False, error=f"No se pudo cancelar la sesión {session_id}")


class OpenCodeLogTool(Tool):
    """Lee el log de una sesión de opencode."""

    name = "opencode_log"
    description = "Muestra el log de una sesión de opencode específica."
    risk_level = RiskLevel.SAFE
    input_schema = {
        "type": "object",
        "properties": {
            "session_id": {
                "type": "string",
                "description": "ID de la sesión.",
            },
            "lineas": {
                "type": "integer",
                "description": "Número de líneas recientes a mostrar (default 50).",
            },
        },
        "required": ["session_id"],
    }

    def __init__(self, manager: OpenCodeManager) -> None:
        self._manager = manager

    async def execute(self, **kwargs: Any) -> ToolResult:
        session_id = kwargs["session_id"]
        lineas = kwargs.get("lineas", 50)

        session = self._manager.get_session(session_id)
        if session is None:
            return ToolResult(success=False, error=f"Sesión no encontrada: {session_id}")

        log_content = self._manager.get_session_log(session_id, tail=lineas)
        if not log_content:
            return ToolResult(success=True, output="(Log vacío o aún no disponible)")

        return ToolResult(success=True, output=log_content)
