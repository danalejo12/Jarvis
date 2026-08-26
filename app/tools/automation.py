from __future__ import annotations

import asyncio
from typing import Any

from app.automation.models import Automation
from app.automation.storage import list_automations, save_automation
from app.automation.triggers import validate_trigger
from app.interfaces.tool import RiskLevel, Tool, ToolResult
from app.memory.vault import ObsidianVault

_TRIGGER_HELP = (
    "'daily@HH:MM' (todos los días a esa hora), 'every:Nm' o 'every:Nh' "
    "(cada N minutos/horas), o 'once:YYYY-MM-DDTHH:MM' (una sola vez)."
)


class CreateAutomationTool(Tool):
    name = "crear_automatizacion"
    description = (
        "Crea una automatización que JARVIS ejecuta solo, sin que el usuario tenga que "
        "pedirlo cada vez. El trigger define cuándo: " + _TRIGGER_HELP + " El prompt es la "
        "instrucción que JARVIS se dará a sí mismo cuando se dispare — puede incluir "
        "condiciones en lenguaje natural, ej. 'Solo si es lunes, recuérdame la reunión semanal'."
    )
    risk_level = RiskLevel.MEDIUM
    input_schema = {
        "type": "object",
        "properties": {
            "nombre": {"type": "string", "description": "Nombre único de la automatización."},
            "trigger": {"type": "string", "description": _TRIGGER_HELP},
            "prompt": {
                "type": "string",
                "description": "Instrucción (y condición, si aplica) a ejecutar cuando se dispare.",
            },
        },
        "required": ["nombre", "trigger", "prompt"],
    }

    def __init__(self, vault: ObsidianVault) -> None:
        self._vault = vault

    async def execute(self, **kwargs: Any) -> ToolResult:
        trigger = kwargs["trigger"]
        try:
            validate_trigger(trigger)
        except ValueError as exc:
            return ToolResult(success=False, error=str(exc))

        automation = Automation(name=kwargs["nombre"], trigger=trigger, prompt=kwargs["prompt"])
        await asyncio.to_thread(save_automation, self._vault, automation)
        return ToolResult(success=True, output=f"Automatización '{automation.name}' creada ({trigger}).")


class EditAutomationTool(Tool):
    name = "editar_automatizacion"
    description = (
        "Modifica el trigger o el prompt de una automatización existente por su nombre. "
        "Solo cambia los campos que se proporcionen; los demás se mantienen."
    )
    risk_level = RiskLevel.MEDIUM
    input_schema = {
        "type": "object",
        "properties": {
            "nombre": {"type": "string", "description": "Nombre de la automatización a editar."},
            "trigger": {"type": "string", "description": "Nuevo trigger (opcional). " + _TRIGGER_HELP},
            "prompt": {"type": "string", "description": "Nuevo prompt (opcional)."},
        },
        "required": ["nombre"],
    }

    def __init__(self, vault: ObsidianVault) -> None:
        self._vault = vault

    async def execute(self, **kwargs: Any) -> ToolResult:
        nombre = kwargs["nombre"]
        automations = await asyncio.to_thread(list_automations, self._vault)
        existente = next((a for a in automations if a.name == nombre), None)
        if existente is None:
            return ToolResult(success=False, error=f"No existe una automatización llamada '{nombre}'.")

        nuevo_trigger = kwargs.get("trigger", existente.trigger)
        nuevo_prompt = kwargs.get("prompt", existente.prompt)

        if "trigger" in kwargs:
            try:
                validate_trigger(nuevo_trigger)
            except ValueError as exc:
                return ToolResult(success=False, error=str(exc))

        actualizada = Automation(
            name=existente.name,
            trigger=nuevo_trigger,
            prompt=nuevo_prompt,
            enabled=existente.enabled,
            last_run=existente.last_run,
        )
        await asyncio.to_thread(save_automation, self._vault, actualizada)
        cambios = []
        if "trigger" in kwargs:
            cambios.append(f"trigger: {nuevo_trigger}")
        if "prompt" in kwargs:
            cambios.append("prompt actualizado")
        return ToolResult(success=True, output=f"Automatización '{nombre}' editada: {', '.join(cambios)}.")


class ListAutomationsTool(Tool):
    name = "listar_automatizaciones"
    description = (
        "Lista las automatizaciones configuradas: su trigger, si están habilitadas, "
        "y cuándo corrieron por última vez."
    )
    risk_level = RiskLevel.SAFE
    input_schema = {"type": "object", "properties": {}}

    def __init__(self, vault: ObsidianVault) -> None:
        self._vault = vault

    async def execute(self, **kwargs: Any) -> ToolResult:
        automations = await asyncio.to_thread(list_automations, self._vault)
        if not automations:
            return ToolResult(success=True, output="No hay automatizaciones configuradas todavía.")

        lineas = [
            f"- {a.name} [{a.trigger}] "
            f"{'habilitada' if a.enabled else 'deshabilitada'} — "
            f"última ejecución: {a.last_run or 'nunca'}"
            for a in automations
        ]
        return ToolResult(success=True, output="\n".join(lineas))


class ToggleAutomationTool(Tool):
    name = "activar_desactivar_automatizacion"
    description = "Habilita o deshabilita una automatización existente por su nombre, sin borrarla."
    risk_level = RiskLevel.LOW
    input_schema = {
        "type": "object",
        "properties": {
            "nombre": {"type": "string"},
            "habilitada": {"type": "boolean"},
        },
        "required": ["nombre", "habilitada"],
    }

    def __init__(self, vault: ObsidianVault) -> None:
        self._vault = vault

    async def execute(self, **kwargs: Any) -> ToolResult:
        nombre = kwargs["nombre"]
        habilitada = bool(kwargs["habilitada"])

        automations = await asyncio.to_thread(list_automations, self._vault)
        existente = next((a for a in automations if a.name == nombre), None)
        if existente is None:
            return ToolResult(success=False, error=f"No existe una automatización llamada '{nombre}'.")

        actualizada = Automation(
            name=existente.name,
            trigger=existente.trigger,
            prompt=existente.prompt,
            enabled=habilitada,
            last_run=existente.last_run,
        )
        await asyncio.to_thread(save_automation, self._vault, actualizada)
        estado = "habilitada" if habilitada else "deshabilitada"
        return ToolResult(success=True, output=f"Automatización '{nombre}' {estado}.")
