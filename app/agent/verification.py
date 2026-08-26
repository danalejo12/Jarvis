from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.agent.planner import Plan
from app.agent.task import Task


@dataclass
class VerificationResult:
    """`## 21`/`## 22`: nunca confía en que el LLM "diga" que terminó —
    solo en evidencia real ya registrada en la `Task` (resultados reales de
    `TestRunnerTool`, guardados en `task.test_results`)."""

    verified: bool
    reason: str
    evidence: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {"verified": self.verified, "reason": self.reason, "evidence": self.evidence}


class VerificationEngine:
    """Responde una sola pregunta: ¿la tarea realmente está terminada?

    Solo se vuelve OBLIGATORIA para tareas cuyo plan incluye un paso de
    verificación real (el flujo insignia de esta fase, `Planner.
    _debug_fix_verify_plan` — identificable por tener un paso "Verificar").
    Para cualquier otra tarea (plan genérico de un paso), no cambia el
    comportamiento existente de `AgentRuntime` — exigir tests reales para
    CUALQUIER solicitud ("¿qué hora es?") rompería todo lo que ya
    funcionaba y no es lo que pide esta fase.
    """

    def applies_to(self, plan: Plan) -> bool:
        return any(step.title == "Verificar" for step in plan.steps)

    def verify(self, task: Task) -> VerificationResult:
        if not task.test_results:
            return VerificationResult(
                verified=False,
                reason="No hay resultados de tests reales todavía (TESTED: NO) — no hay evidencia para verificar.",
            )

        ultimo = task.test_results[-1]
        exito = ultimo.get("success")
        fallidos = ultimo.get("failed")
        pasados = ultimo.get("passed")

        if exito is not True:
            return VerificationResult(
                verified=False,
                reason=f"La última corrida de tests real no fue exitosa (success={exito}).",
                evidence=ultimo,
            )
        if fallidos not in (0, None):
            return VerificationResult(
                verified=False,
                reason=f"Quedan {fallidos} test(s) fallando según la última corrida real.",
                evidence=ultimo,
            )
        if not pasados:
            return VerificationResult(
                verified=False,
                reason="No hay tests reales que hayan pasado (passed=0 o desconocido) — evidencia insuficiente.",
                evidence=ultimo,
            )

        return VerificationResult(
            verified=True,
            reason=f"{pasados} test(s) pasando, 0 fallando — evidencia real de la última corrida.",
            evidence=ultimo,
        )
