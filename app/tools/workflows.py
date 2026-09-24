from __future__ import annotations

import asyncio
from typing import Any, Callable

from app.interfaces.tool import RiskLevel, Tool, ToolResult
from app.memory.vault import ObsidianVault
from app.workflows.history import WorkflowHistory
from app.workflows.models import DSL_HELP, WorkflowDefinitionError, parse_workflow
from app.workflows.runner import WorkflowRunner, running_workflow, summarize
from app.workflows.storage import get_workflow, list_workflows, save_workflow


class CreateWorkflowTool(Tool):
    """Crea o reemplaza un workflow a partir de su YAML. Es también el camino
    de lenguaje natural a workflow: el usuario describe el flujo y el modelo
    escribe el YAML con el formato de la descripción de esta tool.

    `available_tools` es una función (no una lista fija) para validar contra
    las tools registradas en el momento de crear, incluidas las que se
    registran después de esta."""

    name = "crear_workflow"
    description = (
        "Crea (o reemplaza, si ya existe el nombre) un workflow: una secuencia de pasos que JARVIS "
        "ejecuta en orden — tools, pasos de IA y aprobaciones del usuario — pasando el resultado de "
        "un paso al siguiente. Úsala cuando el usuario describa un proceso de varios pasos o quiera "
        "automatizar un flujo. Escribe el YAML con este formato:\n" + DSL_HELP
    )
    risk_level = RiskLevel.MEDIUM
    input_schema = {
        "type": "object",
        "properties": {"yaml": {"type": "string", "description": "Definición completa del workflow en YAML."}},
        "required": ["yaml"],
    }

    def __init__(self, vault: ObsidianVault, available_tools: Callable[[], list[str]]) -> None:
        self._vault = vault
        self._available_tools = available_tools

    def confirmation_details(self, parameters: dict[str, Any]) -> str:
        return f"Definición:\n{parameters.get('yaml', '')}"

    async def execute(self, **kwargs: Any) -> ToolResult:
        try:
            workflow = parse_workflow(kwargs["yaml"])
        except WorkflowDefinitionError as exc:
            return ToolResult(success=False, error=f"Workflow inválido: {exc}")

        disponibles = set(self._available_tools())
        desconocidas = sorted({p.tool for p in workflow.steps if p.kind == "tool"} - disponibles)
        if desconocidas:
            return ToolResult(
                success=False,
                error=f"Workflow inválido: tools inexistentes: {', '.join(desconocidas)}.",
            )

        await asyncio.to_thread(save_workflow, self._vault, workflow)
        programado = f", programado ({workflow.trigger})" if workflow.trigger else ""
        return ToolResult(
            success=True,
            output=f"Workflow '{workflow.name}' guardado: {len(workflow.steps)} pasos{programado}.",
        )


class ListWorkflowsTool(Tool):
    name = "listar_workflows"
    description = "Lista los workflows guardados con sus pasos, entradas y programación."
    risk_level = RiskLevel.SAFE
    input_schema = {"type": "object", "properties": {}}

    def __init__(self, vault: ObsidianVault) -> None:
        self._vault = vault

    async def execute(self, **kwargs: Any) -> ToolResult:
        workflows = await asyncio.to_thread(list_workflows, self._vault)
        if not workflows:
            return ToolResult(success=True, output="No hay workflows guardados.")
        lineas = []
        for w in workflows:
            estado = "" if w.enabled else " [deshabilitado]"
            programa = f" — {w.trigger}" if w.trigger else ""
            lineas.append(f"- {w.name}{programa}{estado}: {w.description or 'sin descripción'}")
            lineas.append(f"  pasos: {', '.join(p.id for p in w.steps)}")
            if w.inputs:
                lineas.append(f"  entradas: {', '.join(w.inputs)}")
        return ToolResult(success=True, output="\n".join(lineas))


class RunWorkflowTool(Tool):
    """Ejecuta un workflow ahora. Riesgo LOW a propósito: la tool en sí no
    hace nada peligroso — cada paso pasa por su propio control de permisos
    (una tool HIGH dentro del workflow pide confirmación igual que en el
    chat), así que pedir confirmación también acá sería preguntar dos veces."""

    name = "ejecutar_workflow"
    description = (
        "Ejecuta ahora un workflow guardado, por nombre, y devuelve el resultado de cada paso. "
        "Las tools de riesgo dentro del workflow piden confirmación como siempre."
    )
    risk_level = RiskLevel.LOW
    input_schema = {
        "type": "object",
        "properties": {
            "nombre": {"type": "string", "description": "Nombre del workflow."},
            "entradas": {"type": "object", "description": "Valores para las entradas del workflow (opcional)."},
        },
        "required": ["nombre"],
    }

    def __init__(self, vault: ObsidianVault, runner_factory: Callable[[], WorkflowRunner]) -> None:
        self._vault = vault
        self._runner_factory = runner_factory

    async def execute(self, **kwargs: Any) -> ToolResult:
        en_curso = running_workflow()
        if en_curso is not None:
            return ToolResult(
                success=False,
                error=f"No se puede lanzar un workflow desde dentro de otro (en curso: '{en_curso}').",
            )
        workflow = await asyncio.to_thread(get_workflow, self._vault, kwargs["nombre"])
        if workflow is None:
            return ToolResult(success=False, error=f"No existe el workflow '{kwargs['nombre']}'.")
        if not workflow.enabled:
            return ToolResult(success=False, error=f"El workflow '{workflow.name}' está deshabilitado.")

        run = await self._runner_factory().run(workflow, kwargs.get("entradas") or {})
        return ToolResult(success=run.status == "success", output=summarize(run), error=run.error)


class WorkflowHistoryTool(Tool):
    name = "historial_workflows"
    description = "Muestra las últimas ejecuciones de workflows (de uno en particular o de todos) y el resultado de cada paso."
    risk_level = RiskLevel.SAFE
    input_schema = {
        "type": "object",
        "properties": {
            "nombre": {"type": "string", "description": "Workflow a consultar. Omitir para ver todos."},
            "limite": {"type": "integer", "description": "Cuántas ejecuciones mostrar (default 5)."},
        },
    }

    def __init__(self, history: WorkflowHistory) -> None:
        self._history = history

    async def execute(self, **kwargs: Any) -> ToolResult:
        limite = max(1, min(int(kwargs.get("limite") or 5), 20))
        runs = await asyncio.to_thread(self._history.recent, kwargs.get("nombre"), limite)
        if not runs:
            return ToolResult(success=True, output="No hay ejecuciones registradas.")
        bloques = [f"{r.started_at[:16]} ({r.trigger})\n{summarize(r)}" for r in runs]
        return ToolResult(success=True, output="\n\n".join(bloques))
