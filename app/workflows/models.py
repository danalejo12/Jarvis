from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

import yaml

from app.automation.triggers import validate_trigger

STEP_KINDS = ("tool", "prompt", "approval")
ON_ERROR = ("stop", "continue")
_STEP_ID = re.compile(r"^[a-z_][a-z0-9_]*$")
_EVERY_MINUTES = re.compile(r"^every:(\d+)m$")
MIN_EVERY_MINUTES = 5

# Un workflow no puede lanzar otro workflow desde un paso: evita recursión
# infinita (A llama a B que llama a A) y que un workflow se programe solo.
FORBIDDEN_STEP_TOOLS = frozenset({"ejecutar_workflow", "crear_workflow"})

DSL_HELP = """\
nombre: resumen-diario            # único
descripcion: Qué hace             # opcional
trigger: daily@08:00              # opcional: daily@HH:MM, every:Nm, every:Nh, once:YYYY-MM-DDTHH:MM
entradas:                         # opcional: nombre -> valor por defecto (null = obligatoria)
  carpeta: C:/Users/yo/Documentos
pasos:
  - id: listar                    # [a-z0-9_], único
    tool: listar_archivos         # paso de tool: pasa por permisos/confirmación como siempre
    args: {ruta: "{{ entradas.carpeta }}"}
  - id: resumen
    prompt: "Resume esto: {{ pasos.listar.output }}"   # paso de IA
    si: "pasos.listar.success"    # opcional: condición (expresión Jinja2); si es falsa, se salta
    reintentos: 1                 # opcional: reintentos ante fallo (máx. 5)
    si_falla: continue            # opcional: stop (default) o continue
  - id: ok
    aprobacion: "¿Envío el resumen?"   # pausa hasta que el usuario apruebe; si no, se detiene
  - id: enviar
    tool: enviar_notificacion
    args: {mensaje: "{{ pasos.resumen.output }}"}
Variables en plantillas: entradas.X, pasos.ID.output / .success / .error, ahora (fecha y hora).
"""


class WorkflowDefinitionError(ValueError):
    """El YAML no es un workflow válido. El mensaje dice qué campo está mal."""


@dataclass(frozen=True)
class WorkflowStep:
    id: str
    kind: str  # uno de STEP_KINDS
    tool: str | None = None
    args: dict[str, Any] = field(default_factory=dict)
    prompt: str | None = None
    message: str | None = None
    condition: str | None = None
    retries: int = 0
    on_error: str = "stop"


@dataclass(frozen=True)
class WorkflowDefinition:
    name: str
    steps: tuple[WorkflowStep, ...]
    description: str = ""
    trigger: str | None = None
    enabled: bool = True
    # nombre -> valor por defecto; None = obligatoria.
    inputs: dict[str, Any] = field(default_factory=dict)
    source: str = ""  # YAML original, se guarda tal cual (ver `WorkflowStore`)


def parse_workflow(source: str) -> WorkflowDefinition:
    """YAML (formato `DSL_HELP`) -> `WorkflowDefinition` validada. Valida
    todo lo que se puede validar sin ejecutar: campos, ids únicos, tipo de
    paso, trigger, que las plantillas no referencien pasos posteriores. Que
    la tool exista se valida al crear (`crear_workflow`), no acá: el
    registro de tools no es de este módulo."""
    try:
        data = yaml.safe_load(source)
    except yaml.YAMLError as exc:
        raise WorkflowDefinitionError(f"YAML inválido: {exc}") from exc
    if not isinstance(data, dict):
        raise WorkflowDefinitionError("El workflow debe ser un objeto YAML con 'nombre' y 'pasos'.")

    if isinstance(data.get("nombre"), bool):
        # YAML lee `nombre: No` / `Off` / `Sí` como booleano, y el texto
        # original ya no se puede recuperar.
        raise WorkflowDefinitionError(
            "'nombre' se leyó como verdadero/falso: ponlo entre comillas (ej. nombre: \"Off\")."
        )
    nombre = str(data.get("nombre") or "").strip()
    if not nombre:
        raise WorkflowDefinitionError("Falta 'nombre'.")

    trigger = data.get("trigger")
    if trigger is not None:
        trigger = str(trigger).strip()
        try:
            validate_trigger(trigger)
        except ValueError as exc:
            raise WorkflowDefinitionError(str(exc)) from exc
        cada = _EVERY_MINUTES.match(trigger)
        if cada and int(cada.group(1)) < MIN_EVERY_MINUTES:
            # Un workflow corre varios pasos (y llamadas al modelo): cada
            # 1 minuto es costo y carga sin sentido para un asistente.
            raise WorkflowDefinitionError(
                f"Un workflow no puede repetirse más seguido que cada {MIN_EVERY_MINUTES} minutos."
            )

    entradas = data.get("entradas") or {}
    if not isinstance(entradas, dict):
        raise WorkflowDefinitionError("'entradas' debe ser un mapa nombre -> valor por defecto.")

    pasos_raw = data.get("pasos")
    if not isinstance(pasos_raw, list) or not pasos_raw:
        raise WorkflowDefinitionError("'pasos' debe ser una lista con al menos un paso.")

    pasos: list[WorkflowStep] = []
    vistos: set[str] = set()
    for i, raw in enumerate(pasos_raw, start=1):
        paso = _parse_step(raw, i)
        if paso.id in vistos:
            raise WorkflowDefinitionError(f"Paso {i}: id '{paso.id}' repetido.")
        _check_forward_references(paso, vistos, set(_all_step_ids(pasos_raw)))
        vistos.add(paso.id)
        pasos.append(paso)

    return WorkflowDefinition(
        name=nombre,
        description=str(data.get("descripcion") or ""),
        trigger=trigger,
        enabled=bool(data.get("habilitado", True)),
        inputs=dict(entradas),
        steps=tuple(pasos),
        source=source,
    )


def _parse_step(raw: Any, posicion: int) -> WorkflowStep:
    if not isinstance(raw, dict):
        raise WorkflowDefinitionError(f"Paso {posicion}: debe ser un objeto.")
    step_id = str(raw.get("id") or "").strip()
    if not _STEP_ID.match(step_id):
        raise WorkflowDefinitionError(
            f"Paso {posicion}: 'id' obligatorio, solo minúsculas, números y '_' (ej. 'leer_correo')."
        )

    tipos = [k for k in ("tool", "prompt", "aprobacion") if raw.get(k) is not None]
    if len(tipos) != 1:
        raise WorkflowDefinitionError(
            f"Paso '{step_id}': debe tener exactamente uno de 'tool', 'prompt' o 'aprobacion'."
        )

    reintentos = raw.get("reintentos", 0)
    if not isinstance(reintentos, int) or not 0 <= reintentos <= 5:
        raise WorkflowDefinitionError(f"Paso '{step_id}': 'reintentos' debe ser un entero entre 0 y 5.")
    si_falla = raw.get("si_falla", "stop")
    if si_falla not in ON_ERROR:
        raise WorkflowDefinitionError(f"Paso '{step_id}': 'si_falla' debe ser 'stop' o 'continue'.")

    comunes = {
        "id": step_id,
        "condition": str(raw["si"]) if raw.get("si") is not None else None,
        "retries": reintentos,
        "on_error": si_falla,
    }
    if tipos[0] == "tool":
        tool = str(raw["tool"])
        if tool in FORBIDDEN_STEP_TOOLS:
            raise WorkflowDefinitionError(f"Paso '{step_id}': un workflow no puede usar '{tool}'.")
        args = raw.get("args") or {}
        if not isinstance(args, dict):
            raise WorkflowDefinitionError(f"Paso '{step_id}': 'args' debe ser un mapa.")
        return WorkflowStep(kind="tool", tool=tool, args=args, **comunes)
    if tipos[0] == "prompt":
        return WorkflowStep(kind="prompt", prompt=str(raw["prompt"]), **comunes)
    return WorkflowStep(kind="approval", message=str(raw["aprobacion"]), **comunes)


def _all_step_ids(pasos_raw: list[Any]) -> list[str]:
    return [str(p.get("id")) for p in pasos_raw if isinstance(p, dict) and p.get("id")]


_STEP_REF = re.compile(r"pasos\.([a-z_][a-z0-9_]*)")


def _check_forward_references(paso: WorkflowStep, anteriores: set[str], todos: set[str]) -> None:
    """Un paso solo puede leer el resultado de pasos anteriores: referenciar
    uno posterior (o inexistente) siempre sería `undefined` en ejecución, y
    es mejor rechazarlo al crear que descubrirlo a las 8 de la mañana."""
    textos = [paso.prompt or "", paso.message or "", paso.condition or "", yaml.safe_dump(paso.args)]
    for texto in textos:
        for ref in _STEP_REF.findall(texto):
            if ref in anteriores:
                continue
            motivo = "es posterior" if ref in todos or ref == paso.id else "no existe"
            raise WorkflowDefinitionError(
                f"Paso '{paso.id}' usa 'pasos.{ref}', que {motivo}: solo se pueden usar pasos anteriores."
            )
