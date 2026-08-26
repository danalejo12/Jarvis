from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum

from app.agent.error_analyzer import ErrorAnalysis
from app.agent.planner import PlanStep

DEFAULT_MAX_RECOVERY_ATTEMPTS = 3
DEFAULT_WIDE_CHANGE_FILE_THRESHOLD = 3


class RecoveryAction(StrEnum):
    """`## 11`: qué debe pasar después de una falla real."""

    RETRY = "retry"
    FIX = "fix"
    REPLAN = "replan"
    ASK_CONFIRMATION = "ask_confirmation"
    ABORT = "abort"


@dataclass
class RecoveryDecision:
    action: RecoveryAction
    reason: str
    # Instrucción real en lenguaje natural para el próximo `core.think()`
    # (acción FIX) — el LLM real decide qué tools usar, esto no ejecuta nada.
    instruction: str | None = None
    # Pasos de investigación reales a insertar en el plan (acción REPLAN).
    investigation_steps: list[PlanStep] = field(default_factory=list)


class RecoveryEngine:
    """Decide RETRY/FIX/REPLAN/ASK_CONFIRMATION/ABORT (`## 11`) a partir de
    evidencia real (`ErrorAnalysis`), nunca a ciegas (`## 12`):

    error → analizar → identificar evidencia → seleccionar archivos
    relevantes → proponer cambio → [aplicar cambio pasa por ToolRouter,
    fuera de esta clase] → ejecutar tests → comparar resultado.

    NO reemplaza la detección de loops de `AgentRuntime` (`## 15`) — el
    límite de intentos de acá es un eje complementario, por paso de plan,
    no por tarea completa."""

    def __init__(
        self,
        max_recovery_attempts: int = DEFAULT_MAX_RECOVERY_ATTEMPTS,
        wide_change_file_threshold: int = DEFAULT_WIDE_CHANGE_FILE_THRESHOLD,
    ) -> None:
        self._max_recovery_attempts = max_recovery_attempts
        self._wide_change_file_threshold = wide_change_file_threshold

    def decide(self, failed_step: PlanStep, analyses: list[ErrorAnalysis]) -> RecoveryDecision:
        if failed_step.attempts >= self._max_recovery_attempts:
            return RecoveryDecision(
                action=RecoveryAction.ABORT,
                reason=f"Se alcanzó el límite de {self._max_recovery_attempts} intentos de recuperación para el paso '{failed_step.title}'.",
            )

        if not analyses:
            return RecoveryDecision(
                action=RecoveryAction.RETRY,
                reason="No hay evidencia de error específica todavía — se reintenta el paso.",
            )

        if any(not a.recoverable for a in analyses):
            return RecoveryDecision(
                action=RecoveryAction.ABORT,
                reason="Al menos uno de los errores detectados no es recuperable automáticamente (ej. timeout).",
            )

        archivos_afectados = {f for a in analyses for f in a.affected_files}
        if len(archivos_afectados) > self._wide_change_file_threshold:
            return RecoveryDecision(
                action=RecoveryAction.ASK_CONFIRMATION,
                reason=(
                    f"La corrección afectaría {len(archivos_afectados)} archivos distintos "
                    f"(> {self._wide_change_file_threshold}) — se pide confirmación antes de proceder."
                ),
            )

        if all(a.confidence == "low" for a in analyses):
            pasos = [
                PlanStep(title=f"Investigar: {a.error_type}", description=self._investigation_instruction(a))
                for a in analyses
            ]
            return RecoveryDecision(
                action=RecoveryAction.REPLAN,
                reason="Ningún error tiene evidencia suficiente para corregir a ciegas — se investiga primero.",
                investigation_steps=pasos,
            )

        return RecoveryDecision(
            action=RecoveryAction.FIX,
            reason="Causa(s) raíz identificada(s) con evidencia real suficiente.",
            instruction=self._fix_instruction(analyses),
        )

    def _fix_instruction(self, analyses: list[ErrorAnalysis]) -> str:
        partes = ["Corregí los siguientes problemas reales detectados en la corrida de tests:"]
        for i, a in enumerate(analyses, 1):
            partes.append(f"{i}. [{a.error_type}] {a.root_cause or a.message}")
            if a.affected_files:
                partes.append(f"   Archivos afectados: {', '.join(a.affected_files)}")
            if a.affected_tests:
                partes.append(f"   Tests afectados: {', '.join(a.affected_tests)}")
            if a.suggested_fix:
                partes.append(f"   Sugerencia: {a.suggested_fix}")
        partes.append(
            "Aplicá los cambios necesarios usando las tools reales disponibles (archivos, git). "
            "No declares que ya está arreglado sin haber modificado nada."
        )
        return "\n".join(partes)

    def _investigation_instruction(self, analysis: ErrorAnalysis) -> str:
        detalle = f"\nArchivos posiblemente relacionados: {', '.join(analysis.affected_files)}" if analysis.affected_files else ""
        return (
            f"No se identificó con certeza la causa de este error real: {analysis.message}{detalle}\n"
            "Investigá (leyendo los archivos reales relevantes, no adivinando) antes de proponer "
            "cualquier corrección."
        )
