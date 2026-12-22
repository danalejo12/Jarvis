from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class PlanStepStatus(StrEnum):
    """Estados de un `PlanStep` — ver `## 5 PLANNER` del pedido."""

    PENDING = "pending"
    READY = "ready"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    BLOCKED = "blocked"
    SKIPPED = "skipped"


@dataclass
class PlanStep:
    """Un paso estructurado del plan. `description` es la instrucción real
    que `AgentRuntime` le entrega a un `JarvisCore.think()` fresco — el LLM
    real decide qué tools usar para cumplirla; el Planner no ejecuta nada
    ni llama a `ToolRouter` directamente."""

    title: str
    description: str
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])
    status: PlanStepStatus = PlanStepStatus.PENDING
    dependencies: list[str] = field(default_factory=list)
    attempts: int = 0
    result: str | None = None
    error: str | None = None
    # Criterio verificable de "paso terminado" (planes generados por el
    # LLM). Vacío en los planes determinísticos, que no cambian.
    done_when: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "description": self.description,
            "status": self.status.value,
            "dependencies": list(self.dependencies),
            "attempts": self.attempts,
            "result": self.result,
            "error": self.error,
            "done_when": self.done_when,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PlanStep:
        return cls(
            id=data["id"],
            title=data["title"],
            description=data["description"],
            status=PlanStepStatus(data.get("status", "pending")),
            dependencies=list(data.get("dependencies", [])),
            attempts=data.get("attempts", 0),
            result=data.get("result"),
            error=data.get("error"),
            done_when=data.get("done_when", ""),
        )


@dataclass
class Plan:
    """`goal`/`rationale`/`steps`/`status` tal como pide `## 5`.
    `current_step`/`completed_steps`/`failed_steps` se derivan de
    `steps` (no se duplican como estado separado que pueda desincronizarse)."""

    goal: str
    rationale: str = ""
    steps: list[PlanStep] = field(default_factory=list)
    status: str = "pending"  # pending | running | completed | failed

    @property
    def current_step(self) -> PlanStep | None:
        return next((s for s in self.steps if s.status == PlanStepStatus.RUNNING), None)

    @property
    def completed_steps(self) -> list[PlanStep]:
        return [s for s in self.steps if s.status == PlanStepStatus.COMPLETED]

    @property
    def failed_steps(self) -> list[PlanStep]:
        return [s for s in self.steps if s.status == PlanStepStatus.FAILED]

    def step_by_id(self, step_id: str) -> PlanStep | None:
        return next((s for s in self.steps if s.id == step_id), None)

    def next_ready_step(self) -> PlanStep | None:
        """Primer paso ejecutable: PENDING/READY con todas sus dependencias
        ya COMPLETED. Marca BLOCKED a los que todavía no pueden correr —
        nunca inventa progreso, solo refleja el estado real de dependencias."""
        completed_ids = {s.id for s in self.steps if s.status == PlanStepStatus.COMPLETED}
        candidato: PlanStep | None = None
        for step in self.steps:
            if step.status not in (PlanStepStatus.PENDING, PlanStepStatus.READY, PlanStepStatus.BLOCKED):
                continue
            if all(dep in completed_ids for dep in step.dependencies):
                step.status = PlanStepStatus.READY
                if candidato is None:
                    candidato = step
            else:
                step.status = PlanStepStatus.BLOCKED
        return candidato

    def is_complete(self) -> bool:
        return bool(self.steps) and all(
            s.status in (PlanStepStatus.COMPLETED, PlanStepStatus.SKIPPED) for s in self.steps
        )

    def has_unrecoverable_failure(self) -> PlanStep | None:
        return next((s for s in self.steps if s.status == PlanStepStatus.FAILED), None)

    def to_dict(self) -> dict[str, Any]:
        return {
            "goal": self.goal,
            "rationale": self.rationale,
            "steps": [s.to_dict() for s in self.steps],
            "current_step_id": self.current_step.id if self.current_step else None,
            "completed_step_ids": [s.id for s in self.completed_steps],
            "failed_step_ids": [s.id for s in self.failed_steps],
            "status": self.status,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Plan:
        return cls(
            goal=data["goal"],
            rationale=data.get("rationale", ""),
            steps=[PlanStep.from_dict(s) for s in data.get("steps", [])],
            status=data.get("status", "pending"),
        )


_DEBUG_KEYWORDS = (
    "corrig", "arregl", "fix", "bug", "error", "errores", "falla", "fallan",
    "roto", "rotos", "romp",
)


def is_debug_request(description: str) -> bool:
    """Único punto de verdad para "¿esta solicitud pide corregir errores del
    proyecto?" — usado por `Planner.create_plan` y, sin duplicar la lista de
    palabras clave, por la capa de voz (`JarvisWindow`) para decidir si una
    frase hablada debe lanzar una `Task` real en vez de un turno de chat."""
    texto = description.lower()
    return any(k in texto for k in _DEBUG_KEYWORDS)


_BUILD_VERBS = (
    "crea", "creá", "creame", "créame", "implementa", "implementá",
    "escribime", "escribeme", "escribí", "escribi", "hazme", "haceme",
    "programa", "programá", "desarrolla", "desarrollá", "agregá", "agrega",
)
_CODE_NOUNS = (
    "función", "funcion", "clase", "script", "endpoint", "método", "metodo",
    "módulo", "modulo", "componente", "feature", "funcionalidad",
)


def is_build_request(description: str) -> bool:
    """"¿Esta solicitud pide construir código nuevo?" (Fase Reliability, Fase
    7) — distinto de `is_debug_request`: acá no hay una falla previa que
    reproducir, hay que implementar y verificar desde cero. Exige un verbo
    de construcción Y un sustantivo de código para evitar falsos positivos
    genéricos (ej. "creá una lista de compras" no debería armar un plan de
    ingeniería)."""
    texto = description.lower()
    return any(v in texto for v in _BUILD_VERBS) and any(n in texto for n in _CODE_NOUNS)


class Planner:
    """Convierte una solicitud en un `Plan` estructurado (`## 5`/`## 6`).

    A propósito, NO es un planificador de propósito general prompteado al
    LLM libremente: el plan para el escenario insignia de esta fase
    ("corregí los errores de mi proyecto") es determinístico — código real,
    no una llamada al LLM que podría inventar pasos sin sentido y sería
    imposible de probar de forma confiable. Para cualquier otra solicitud,
    un plan de un único paso preserva el comportamiento actual de
    `AgentRuntime` (un turno de `core.think()`), en vez de fabricar una
    planificación general que esta fase no pide construir.

    Cada `PlanStep.description` es una instrucción real en lenguaje natural
    — el LLM real, corriendo dentro de `JarvisCore.think()`, decide qué
    tools reales usar para cumplirla. El Planner nunca ejecuta nada.
    """

    def create_plan(self, description: str) -> Plan:
        if is_debug_request(description):
            return self._debug_fix_verify_plan(description)
        if is_build_request(description):
            return self._build_feature_plan(description)
        return self._single_step_plan(description)

    def _single_step_plan(self, description: str) -> Plan:
        paso = PlanStep(title="Ejecutar solicitud", description=description)
        return Plan(goal=description, rationale="Solicitud genérica: plan de un único paso.", steps=[paso])

    def _debug_fix_verify_plan(self, description: str) -> Plan:
        inspeccionar = PlanStep(
            title="Inspeccionar repositorio",
            description=(
                "Usá la tool 'git' con operacion='repository_status' para revisar el estado "
                "real del repositorio del workspace (rama actual, archivos modificados o sin "
                "trackear). Si el directorio no es un repositorio git, seguí igual."
            ),
        )
        descubrir = PlanStep(
            title="Descubrir tests",
            description=(
                "Usá la tool 'ejecutar_tests' con operacion='discover' para detectar qué "
                "framework de tests usa el proyecto real. NO ejecutes tests en este paso."
            ),
            dependencies=[inspeccionar.id],
        )
        correr = PlanStep(
            title="Ejecutar tests",
            description=(
                "Usá la tool 'ejecutar_tests' con operacion='run' y el framework detectado en "
                "el paso anterior para correr la suite de tests real del proyecto."
            ),
            dependencies=[descubrir.id],
        )
        analizar = PlanStep(
            title="Analizar fallas",
            description=(
                "Revisá el resultado REAL de la corrida de tests del paso anterior: qué tests "
                "fallaron, con qué mensaje de error, en qué archivo."
            ),
            dependencies=[correr.id],
        )
        corregir = PlanStep(
            title="Aplicar correcciones",
            description=(
                "Corregí las causas raíz reales de los tests que fallaron, según lo que pidió "
                f"el usuario: {description!r}. Modificá solo los archivos necesarios — no "
                "reescribas código que ya funciona."
            ),
            dependencies=[analizar.id],
        )
        recorrer = PlanStep(
            title="Volver a ejecutar tests",
            description=(
                "Usá la tool 'ejecutar_tests' con operacion='run' de nuevo, mismo framework, "
                "para confirmar con evidencia real si las correcciones funcionaron."
            ),
            dependencies=[corregir.id],
        )
        verificar = PlanStep(
            title="Verificar",
            description=(
                "Reportá el resultado REAL de la última corrida de tests: cuántos pasan, "
                "cuántos siguen fallando. No declares la tarea terminada vos mismo — eso lo "
                "decide el sistema en base a esta evidencia."
            ),
            dependencies=[recorrer.id],
        )

        return Plan(
            goal=description,
            rationale=(
                "Solicitud de corrección de errores — ciclo real "
                "inspect → discover tests → run tests → analyze → fix → retest → verify."
            ),
            steps=[inspeccionar, descubrir, correr, analizar, corregir, recorrer, verificar],
        )

    def _build_feature_plan(self, description: str) -> Plan:
        """Plan real para "construí algo nuevo" (`is_build_request`, Fase
        Reliability/Fase 7) — a diferencia del de corrección de errores, acá
        no hay una falla previa que reproducir: se implementa primero y
        recién después se obtiene evidencia real de tests. Reusa
        EXACTAMENTE los mismos títulos "Volver a ejecutar tests"/"Verificar"
        que el plan de corrección — son los que `AgentRuntime`
        (`_RETEST_STEP_TITLE`) y `VerificationEngine.applies_to` reconocen
        de verdad, así que este plan se engancha al mismo ciclo real de
        recuperación/verificación sin tocar ninguno de los dos."""
        inspeccionar = PlanStep(
            title="Inspeccionar repositorio",
            description=(
                "Usá la tool 'git' con operacion='repository_status' para revisar el estado "
                "real del repositorio del workspace (rama actual, archivos modificados o sin "
                "trackear). Si el directorio no es un repositorio git, seguí igual."
            ),
        )
        descubrir = PlanStep(
            title="Descubrir tests",
            description=(
                "Usá la tool 'ejecutar_tests' con operacion='discover' para detectar qué "
                "framework de tests usa el proyecto real. NO ejecutes tests en este paso."
            ),
            dependencies=[inspeccionar.id],
        )
        implementar = PlanStep(
            title="Implementar funcionalidad",
            description=(
                f"Implementá de verdad lo que pidió el usuario: {description!r}. Inspeccioná el "
                "código real del proyecto primero para entender dónde encaja. Escribí también un "
                "test real que cubra el comportamiento nuevo (usando el framework detectado en el "
                "paso anterior) — no declares la tarea terminada sin un test real que la ejercite."
            ),
            dependencies=[descubrir.id],
        )
        correr = PlanStep(
            title="Ejecutar tests",
            description=(
                "Usá la tool 'ejecutar_tests' con operacion='run' y el framework detectado para "
                "correr la suite real del proyecto, incluido el test nuevo real que acabás de escribir."
            ),
            dependencies=[implementar.id],
        )
        analizar = PlanStep(
            title="Analizar resultado",
            description=(
                "Revisá el resultado REAL de la corrida de tests del paso anterior: si el test "
                "nuevo (u otro) falló, con qué mensaje de error, en qué archivo."
            ),
            dependencies=[correr.id],
        )
        ajustar = PlanStep(
            title="Ajustar implementación",
            description=(
                f"Si algún test real falló, corregí la implementación real hasta que el "
                f"comportamiento pedido ({description!r}) funcione de verdad. Si ya todos los "
                "tests reales pasaron, no hace falta tocar nada más."
            ),
            dependencies=[analizar.id],
        )
        recorrer = PlanStep(
            title="Volver a ejecutar tests",
            description=(
                "Usá la tool 'ejecutar_tests' con operacion='run' de nuevo, mismo framework, "
                "para confirmar con evidencia real si la implementación funciona."
            ),
            dependencies=[ajustar.id],
        )
        verificar = PlanStep(
            title="Verificar",
            description=(
                "Reportá el resultado REAL de la última corrida de tests: cuántos pasan, "
                "cuántos siguen fallando. No declares la tarea terminada vos mismo — eso lo "
                "decide el sistema en base a esta evidencia."
            ),
            dependencies=[recorrer.id],
        )

        return Plan(
            goal=description,
            rationale=(
                "Solicitud de construir funcionalidad nueva — ciclo real "
                "inspect → discover tests → implement + write test → run tests → analyze → "
                "adjust → retest → verify."
            ),
            steps=[inspeccionar, descubrir, implementar, correr, analizar, ajustar, recorrer, verificar],
        )

    def insert_steps_before(self, plan: Plan, target_step_id: str, new_steps: list[PlanStep]) -> None:
        """Plan adaptativo (`## 6`): inserta pasos nuevos ANTES de un paso
        existente y hace que ese paso dependa de ellos — así se reintenta
        automáticamente una vez que la investigación insertada termine.
        Nunca se llama sola: quien decide QUÉ investigar es `RecoveryEngine`
        (con evidencia real de `ErrorAnalyzer`), esto solo aplica la
        mutación estructural."""
        if not new_steps:
            return
        idx = next((i for i, s in enumerate(plan.steps) if s.id == target_step_id), None)
        if idx is None:
            plan.steps.extend(new_steps)
            return
        objetivo = plan.steps[idx]
        plan.steps[idx:idx] = new_steps
        objetivo.dependencies = list(objetivo.dependencies) + [s.id for s in new_steps]
        objetivo.status = PlanStepStatus.PENDING
        objetivo.error = None
