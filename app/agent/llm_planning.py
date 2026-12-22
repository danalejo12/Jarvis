"""Planificación y verificación de pasos con el LLM.

El `Planner` determinístico solo sabe armar planes para "corregí errores" y
"construí código"; cualquier otra solicitud quedaba como un único paso sin
verificación — "terminado" era lo que el modelo dijera. Este módulo agrega:

- `draft_plan`: el LLM divide una solicitud general en pasos concretos, cada
  uno con un criterio verificable de terminado (`done_when`).
- `step_prompt`: la instrucción de cada paso incluye el objetivo y lo que
  ya hicieron los pasos anteriores (cada paso corre en un core fresco, sin
  memoria propia).
- `check_step`: un juez LLM compara el resultado del paso (y las salidas
  reales de las herramientas) contra el criterio; si no se cumple, el
  runtime reintenta el paso con ese feedback.

Ante cualquier fallo del proveedor se degrada al comportamiento anterior
(plan de un paso / paso aceptado) en vez de romper la tarea.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

from app.agent.planner import Plan, PlanStep
from app.core.logging_setup import get_logger
from app.interfaces.llm_provider import LLMProvider, Message

log = get_logger("agent.llm_planning")

MAX_PLAN_STEPS = 8
_RESULT_PREVIEW = 900
_EVIDENCE_PREVIEW = 2500

_PLAN_PROMPT = """Eres el planificador de JARVIS, un agente con herramientas reales (web, archivos,
ejecutar código, documentos, correo, calendario, sistema). Divide la solicitud del usuario en
pasos concretos y ejecutables, en orden. Reglas:
- Entre 1 y {max_steps} pasos. Si la solicitud es simple, UN solo paso.
- Cada paso produce algo verificable (un archivo, un resultado, una respuesta con datos).
- "done_when" describe cómo comprobar que el paso quedó bien, con hechos observables
  (ej. "existe C:/.../informe.pdf con las 3 secciones", "el script corre sin errores e imprime el total").
- No inventes datos que el usuario no dio; si falta algo imprescindible, el primer paso es preguntarlo.

Responde SOLO con JSON válido, sin texto extra:
{{"steps": [{{"title": "...", "instruction": "...", "done_when": "..."}}]}}

Solicitud del usuario:
{request}"""

_CHECK_PROMPT = """Eres el verificador de JARVIS. Decide si un paso de una tarea quedó REALMENTE cumplido.
Usa solo la evidencia (resultado del paso y salidas reales de herramientas). Si la evidencia no
demuestra el criterio, o el resultado dice que no pudo hacerlo, NO está cumplido.

Objetivo de la tarea: {goal}
Paso: {title}
Instrucción: {instruction}
Criterio de terminado: {done_when}

Resultado reportado por el agente:
{result}

Salidas reales de herramientas en este paso:
{evidence}

Responde SOLO con JSON: {{"ok": true|false, "reason": "explicación breve y concreta"}}"""


@dataclass(frozen=True)
class StepCheck:
    ok: bool
    reason: str


def _extract_json(text: str) -> dict[str, Any] | None:
    """Primer objeto JSON del texto (tolera ```json ... ``` y texto alrededor)."""
    if not text:
        return None
    limpio = re.sub(r"```(?:json)?", "", text)
    inicio = limpio.find("{")
    while inicio != -1:
        profundidad = 0
        for i in range(inicio, len(limpio)):
            if limpio[i] == "{":
                profundidad += 1
            elif limpio[i] == "}":
                profundidad -= 1
                if profundidad == 0:
                    try:
                        data = json.loads(limpio[inicio : i + 1])
                    except json.JSONDecodeError:
                        break
                    return data if isinstance(data, dict) else None
        inicio = limpio.find("{", inicio + 1)
    return None


async def _ask(provider: LLMProvider, prompt: str) -> str:
    response = await provider.generate([Message(role="user", content=prompt)], tools=None)
    return response.content or ""


async def draft_plan(provider: LLMProvider, request: str) -> Plan | None:
    """Plan de pasos generado por el LLM, o `None` si no se pudo armar uno válido."""
    try:
        texto = await _ask(provider, _PLAN_PROMPT.format(max_steps=MAX_PLAN_STEPS, request=request))
    except Exception:  # noqa: BLE001 — sin plan LLM se usa el plan de un paso de siempre
        log.warning("No se pudo generar el plan con el LLM", exc_info=True)
        return None
    data = _extract_json(texto)
    pasos_raw = data.get("steps") if data else None
    if not isinstance(pasos_raw, list):
        return None
    pasos: list[PlanStep] = []
    for raw in pasos_raw[:MAX_PLAN_STEPS]:
        if not isinstance(raw, dict):
            continue
        instruccion = str(raw.get("instruction") or "").strip()
        if not instruccion:
            continue
        titulo = str(raw.get("title") or instruccion[:60]).strip()
        pasos.append(PlanStep(title=titulo, description=instruccion, done_when=str(raw.get("done_when") or "").strip()))
    if not pasos:
        return None
    # Dependencia lineal: cada paso espera al anterior (mismo modelo que los planes determinísticos).
    for previo, actual in zip(pasos, pasos[1:]):
        actual.dependencies = [previo.id]
    return Plan(goal=request, rationale="Plan generado por el LLM con criterios de terminado.", steps=pasos)


def step_prompt(plan: Plan, step: PlanStep) -> str:
    """Instrucción completa de un paso: objetivo, avance previo, criterio y feedback."""
    partes = [f"Objetivo general de la tarea: {plan.goal}"]
    hechos = [s for s in plan.steps if s is not step and s.result]
    if hechos:
        resumen = "\n".join(f"- {s.title}: {s.result[:_RESULT_PREVIEW]}" for s in hechos)
        partes.append(f"Pasos ya completados y su resultado:\n{resumen}")
    partes.append(f"Paso actual: {step.title}\nInstrucción: {step.description}")
    if step.done_when:
        partes.append(f"Criterio de terminado: {step.done_when}")
    if step.error and step.attempts > 1:
        partes.append(f"El intento anterior NO cumplió el criterio: {step.error}\nCorrígelo en este intento.")
    partes.append(
        "Usa las herramientas que hagan falta para completar ESTE paso. Al terminar, responde con la "
        "evidencia concreta (rutas de archivos, salidas, datos, errores exactos) de lo que hiciste, "
        "porque el siguiente paso solo verá tu respuesta. Si es imposible, dilo y explica por qué."
    )
    return "\n\n".join(partes)


async def check_step(provider: LLMProvider, plan: Plan, step: PlanStep, result: str, evidence: list[str]) -> StepCheck:
    """Juez LLM del criterio de terminado. Sin criterio, o si el juez falla, acepta el paso."""
    if not step.done_when:
        return StepCheck(True, "Paso sin criterio de terminado.")
    evidencia = "\n---\n".join(e[:_EVIDENCE_PREVIEW] for e in evidence[-6:]) or "(ninguna herramienta usada)"
    prompt = _CHECK_PROMPT.format(
        goal=plan.goal, title=step.title, instruction=step.description,
        done_when=step.done_when, result=(result or "")[:_EVIDENCE_PREVIEW], evidence=evidencia,
    )
    try:
        data = _extract_json(await _ask(provider, prompt))
    except Exception:  # noqa: BLE001 — un juez caído no debe bloquear la tarea
        log.warning("Verificación LLM del paso '%s' no disponible", step.title, exc_info=True)
        return StepCheck(True, "Verificación no disponible (proveedor caído).")
    if not data or not isinstance(data.get("ok"), bool):
        return StepCheck(True, "El verificador no devolvió un veredicto válido.")
    return StepCheck(bool(data["ok"]), str(data.get("reason") or ""))


_ACTION_VERBS = (
    "investiga", "busca", "crea", "créa", "genera", "escribe", "redacta", "haz", "hazme",
    "arma", "prepara", "analiza", "compara", "resume", "descarga", "programa", "construye",
    "envía", "envia", "manda", "organiza", "calcula", "grafica", "diseña", "publica", "guarda",
    "muestra", "muéstrame", "muestrame", "implementa", "desarrolla",
)
_MULTISTEP_MARKERS = (
    " y luego ", " después ", " despues ", " y después ", " y despues ", " y finalmente ",
    "de principio a fin", "paso a paso", " informe", " reporte", " presentación", " documento",
    " sitio web", " página web", " pagina web", " aplicación", " aplicacion", " dashboard", " proyecto",
)


def is_multistep_request(text: str) -> bool:
    """¿Pide un trabajo de varios pasos (no una pregunta o una acción suelta)?
    Dos o más verbos de acción, o un verbo + un marcador de entregable/secuencia."""
    texto = f" {text.lower()} "
    if len(texto) < 25 or texto.strip().endswith("?"):
        return False
    verbos = sum(1 for v in _ACTION_VERBS if f" {v} " in texto or texto.lstrip().startswith(f"{v} "))
    marcadores = any(m in texto for m in _MULTISTEP_MARKERS)
    return verbos >= 2 or (verbos >= 1 and marcadores)
