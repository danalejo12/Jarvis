from __future__ import annotations

from typing import Any

from app.interfaces.tool import RiskLevel, Tool, ToolResult


class AskUserTool(Tool):
    """Le permite a JARVIS pausar una tarea real de agente para pedirle al
    usuario un dato que necesita antes de seguir (`WAITING_INPUT`, sprint
    de Reliability) — nunca inventa la respuesta ni sigue adivinando.

    No ejecuta ningún bloqueo acá — devuelve la pregunta de inmediato
    (`ToolResult` normal, mismo camino que cualquier otra tool). Es
    `AgentRuntime` quien, al ver que esta tool específica se ejecutó,
    interrumpe el turno actual y pone la tarea en `WAITING_INPUT`
    (`app/agent/runtime.py::_wire_hooks`) — la tool en sí no sabe nada de
    `Task`/`AgentRuntime`, solo reporta la pregunta real."""

    name = "preguntar_usuario"
    description = (
        "Pausa la tarea actual para pedirle al usuario un dato real que hace "
        "falta antes de continuar (ej. un nombre, una decisión, una "
        "confirmación de detalle). La tarea queda en WAITING_INPUT hasta que "
        "el usuario responda de verdad — nunca inventes la respuesta vos mismo."
    )
    risk_level = RiskLevel.SAFE
    input_schema = {
        "type": "object",
        "properties": {"pregunta": {"type": "string", "description": "La pregunta real para el usuario."}},
        "required": ["pregunta"],
    }

    async def execute(self, **kwargs: Any) -> ToolResult:
        pregunta = kwargs.get("pregunta")
        if not pregunta or not str(pregunta).strip():
            return ToolResult(success=False, error="La pregunta no puede estar vacía.")
        return ToolResult(success=True, output=str(pregunta))
