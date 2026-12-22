"""Planificador determinista y persistente para oportunidades validadas.

El módulo solo convierte evidencia ya validada en un plan de trabajo: nunca
contacta clientes, publica, cobra ni despliega. Esas acciones se representan
como *gates* para que otra capa solicite aprobación humana antes de ejecutarlas.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any

from app.business.models import Opportunity, OpportunityStatus, utc_now
from app.database.db import connect, init_db


class PlanStatus(StrEnum):
    DRAFT = "draft"
    READY = "ready"
    ACTIVE = "active"
    COMPLETED = "completed"
    BLOCKED = "blocked"


class TaskStatus(StrEnum):
    PENDING = "pending"
    AWAITING_APPROVAL = "awaiting_approval"
    APPROVED = "approved"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    BLOCKED = "blocked"
    SKIPPED = "skipped"


class ApprovalKind(StrEnum):
    EXTERNAL_CONTACT = "external_contact"
    PUBLICATION = "publication"
    SPEND = "spend"
    DEPLOYMENT = "deployment"
    PERSONAL_DATA = "personal_data"


@dataclass(frozen=True)
class ApprovalGate:
    gate_id: str
    kind: ApprovalKind
    reason: str
    approved: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.gate_id, "kind": self.kind.value, "reason": self.reason, "approved": self.approved}

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "ApprovalGate":
        return cls(
            gate_id=str(raw["id"]), kind=ApprovalKind(raw["kind"]),
            reason=str(raw["reason"]), approved=bool(raw.get("approved", False)),
        )


@dataclass(frozen=True)
class PlanTask:
    task_id: str
    title: str
    description: str
    depends_on: tuple[str, ...] = ()
    estimated_hours: float = 0.0
    estimated_cost_usd: float = 0.0
    approval_gate_id: str | None = None
    status: TaskStatus = TaskStatus.PENDING

    def __post_init__(self) -> None:
        if not self.task_id or not self.title:
            raise ValueError("Cada tarea requiere id y título.")
        if self.estimated_hours < 0 or self.estimated_cost_usd < 0:
            raise ValueError("Las estimaciones de tiempo y coste no pueden ser negativas.")

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.task_id, "title": self.title, "description": self.description,
            "depends_on": list(self.depends_on), "estimated_hours": self.estimated_hours,
            "estimated_cost_usd": self.estimated_cost_usd, "approval_gate_id": self.approval_gate_id,
            "status": self.status.value,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "PlanTask":
        return cls(
            task_id=str(raw["id"]), title=str(raw["title"]), description=str(raw["description"]),
            depends_on=tuple(str(item) for item in raw.get("depends_on", [])),
            estimated_hours=float(raw.get("estimated_hours", 0)),
            estimated_cost_usd=float(raw.get("estimated_cost_usd", 0)),
            approval_gate_id=raw.get("approval_gate_id"), status=TaskStatus(raw.get("status", TaskStatus.PENDING)),
        )


@dataclass(frozen=True)
class BusinessPlan:
    plan_id: str
    opportunity_id: str
    title: str
    tasks: tuple[PlanTask, ...]
    approval_gates: tuple[ApprovalGate, ...]
    estimated_hours: float
    estimated_cost_usd: float
    status: PlanStatus = PlanStatus.DRAFT
    planner_version: int = 1
    created_at: str = field(default_factory=utc_now)
    updated_at: str = field(default_factory=utc_now)

    def __post_init__(self) -> None:
        task_ids = {task.task_id for task in self.tasks}
        if len(task_ids) != len(self.tasks):
            raise ValueError("Los ids de tarea deben ser únicos.")
        for task in self.tasks:
            unknown = set(task.depends_on) - task_ids
            if unknown:
                raise ValueError(f"La tarea {task.task_id} depende de tareas inexistentes: {sorted(unknown)}")
        gates = {gate.gate_id for gate in self.approval_gates}
        for task in self.tasks:
            if task.approval_gate_id and task.approval_gate_id not in gates:
                raise ValueError(f"La tarea {task.task_id} referencia un gate inexistente.")

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.plan_id, "opportunity_id": self.opportunity_id, "title": self.title,
            "tasks": [task.to_dict() for task in self.tasks],
            "approval_gates": [gate.to_dict() for gate in self.approval_gates],
            "estimated_hours": self.estimated_hours, "estimated_cost_usd": self.estimated_cost_usd,
            "status": self.status.value, "planner_version": self.planner_version,
            "created_at": self.created_at, "updated_at": self.updated_at,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "BusinessPlan":
        return cls(
            plan_id=str(raw["id"]), opportunity_id=str(raw["opportunity_id"]), title=str(raw["title"]),
            tasks=tuple(PlanTask.from_dict(item) for item in raw["tasks"]),
            approval_gates=tuple(ApprovalGate.from_dict(item) for item in raw.get("approval_gates", [])),
            estimated_hours=float(raw["estimated_hours"]), estimated_cost_usd=float(raw["estimated_cost_usd"]),
            status=PlanStatus(raw.get("status", PlanStatus.DRAFT)),
            planner_version=int(raw.get("planner_version", 1)), created_at=str(raw.get("created_at") or utc_now()),
            updated_at=str(raw.get("updated_at") or utc_now()),
        )


def _bounded_estimate(opportunity: Opportunity, key: str, default: float) -> float:
    """Obtiene una hipótesis numérica sin convertirla en un hecho."""
    try:
        value = float(opportunity.estimates.get(key, default))
    except (TypeError, ValueError):
        return default
    return max(0.0, value)


def build_business_plan(opportunity: Opportunity) -> BusinessPlan:
    """Crea siempre la misma estructura para la misma oportunidad validada.

    Las horas y los costes son proyecciones derivadas de las estimaciones de la
    oportunidad; no predicen ventas, gastos reales ni fechas de ingreso.
    """
    if opportunity.status is not OpportunityStatus.VALIDATED:
        raise ValueError("Solo se puede planificar una oportunidad con estado 'validated'.")

    complexity = min(100.0, _bounded_estimate(opportunity, "technical_complexity", 50.0))
    automation = min(100.0, _bounded_estimate(opportunity, "automation_potential", 50.0))
    budget = _bounded_estimate(opportunity, "initial_budget_usd", 0.0)
    build_hours = round(8.0 + complexity * 0.24 + (100.0 - automation) * 0.08, 1)
    plan_id = hashlib.sha256(f"business-plan:v1:{opportunity.opportunity_id}".encode()).hexdigest()[:24]
    contact_gate = ApprovalGate(
        "approval-contact", ApprovalKind.EXTERNAL_CONTACT,
        "Requiere aprobación humana antes de contactar clientes o prospectos.",
    )
    publish_gate = ApprovalGate(
        "approval-publication", ApprovalKind.PUBLICATION,
        "Requiere aprobación humana antes de publicar contenido, anuncios o una oferta.",
    )
    spend_gate = ApprovalGate(
        "approval-spend", ApprovalKind.SPEND,
        "Requiere aprobación humana antes de gastar dinero o contratar servicios.",
    )
    tasks = (
        PlanTask("define-offer", "Definir propuesta de valor", f"Convertir el problema de {opportunity.target_customer} en una oferta verificable.", estimated_hours=3.0),
        PlanTask("scope-mvp", "Delimitar MVP y métricas", "Definir alcance, exclusiones, métricas de aprendizaje y criterios de salida.", ("define-offer",), 4.0),
        PlanTask("build-mvp", "Construir prototipo interno", "Preparar una demostración interna; no desplegarla ni procesar datos personales.", ("scope-mvp",), build_hours),
        PlanTask("prepare-assets", "Preparar activos de validación", "Redactar borradores de mensaje y demostración, sin publicar ni enviarlos.", ("build-mvp",), 3.0),
        PlanTask("approve-spend", "Aprobar presupuesto inicial", "Decidir si se autoriza el presupuesto estimado antes de cualquier gasto.", ("scope-mvp",), 0.5, budget, spend_gate.gate_id, TaskStatus.AWAITING_APPROVAL),
        PlanTask("approve-publication", "Aprobar publicación", "Revisar y aprobar cualquier canal o contenido público.", ("prepare-assets",), 0.5, 0.0, publish_gate.gate_id, TaskStatus.AWAITING_APPROVAL),
        PlanTask("approve-contact", "Aprobar contacto externo", "Revisar destinatarios, mensaje y propósito antes de cada contacto.", ("prepare-assets",), 0.5, 0.0, contact_gate.gate_id, TaskStatus.AWAITING_APPROVAL),
        PlanTask("review-results", "Revisar resultados", "Registrar resultados observados y decidir continuar, cambiar o detener el plan.", ("approve-contact", "approve-publication", "approve-spend"), 2.0),
    )
    total_hours = round(sum(task.estimated_hours for task in tasks), 1)
    total_cost = round(sum(task.estimated_cost_usd for task in tasks), 2)
    return BusinessPlan(
        plan_id=plan_id, opportunity_id=opportunity.opportunity_id,
        title=f"Plan: {opportunity.title}", tasks=tasks,
        approval_gates=(contact_gate, publish_gate, spend_gate),
        estimated_hours=total_hours, estimated_cost_usd=total_cost,
    )


class BusinessPlanStore:
    """Repositorio SQLite de planes; no ejecuta sus tareas."""

    def __init__(self, database_path: Path) -> None:
        self._database_path = database_path
        init_db(database_path)

    def save(self, plan: BusinessPlan) -> None:
        payload = json.dumps(plan.to_dict(), ensure_ascii=False, sort_keys=True)
        with connect(self._database_path) as conn:
            conn.execute(
                """INSERT INTO business_plans
                (plan_id, opportunity_id, title, status, plan_data, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(plan_id) DO UPDATE SET title=excluded.title, status=excluded.status,
                    plan_data=excluded.plan_data, updated_at=excluded.updated_at""",
                (plan.plan_id, plan.opportunity_id, plan.title, plan.status.value, payload, plan.created_at, plan.updated_at),
            )
            conn.commit()

    def get(self, plan_id: str) -> BusinessPlan | None:
        with connect(self._database_path) as conn:
            row = conn.execute("SELECT plan_data FROM business_plans WHERE plan_id = ?", (plan_id,)).fetchone()
        return BusinessPlan.from_dict(json.loads(row["plan_data"])) if row else None

    def list_for_opportunity(self, opportunity_id: str) -> list[BusinessPlan]:
        with connect(self._database_path) as conn:
            rows = conn.execute(
                "SELECT plan_data FROM business_plans WHERE opportunity_id = ? ORDER BY updated_at DESC", (opportunity_id,)
            ).fetchall()
        return [BusinessPlan.from_dict(json.loads(row["plan_data"])) for row in rows]
