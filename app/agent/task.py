from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import StrEnum
from typing import Any

from app.agent.planner import Plan


class TaskStatus(StrEnum):
    """Ciclo de vida de una tarea de ingeniería larga — separado a propósito
    de `JarvisState` (app/application/state.py): una tarea puede seguir
    `EXECUTING` en segundo plano mientras el usuario chatea normalmente
    (`JarvisState.IDLE`/`THINKING`) — son ejes concurrentes, no el mismo
    estado."""

    PENDING = "pending"
    ANALYZING = "analyzing"
    PLANNING = "planning"
    EXECUTING = "executing"
    TESTING = "testing"
    DEBUGGING = "debugging"
    WAITING_CONFIRMATION = "waiting_confirmation"
    WAITING_INPUT = "waiting_input"
    VERIFYING = "verifying"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


def _now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class ToolCallRecord:
    """Un tool call real observado durante la ejecución de una tarea — nunca
    inventado, siempre poblado desde `JarvisCore.on_tool_start`/
    `on_tool_finished`."""

    tool: str
    parameters: dict[str, Any] = field(default_factory=dict)
    success: bool | None = None
    result: str | None = None
    started_at: datetime = field(default_factory=_now)
    finished_at: datetime | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "tool": self.tool,
            "parameters": self.parameters,
            "success": self.success,
            "result": self.result,
            "started_at": self.started_at.isoformat(),
            "finished_at": self.finished_at.isoformat() if self.finished_at else None,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ToolCallRecord:
        return cls(
            tool=data["tool"],
            parameters=data.get("parameters", {}),
            success=data.get("success"),
            result=data.get("result"),
            started_at=datetime.fromisoformat(data["started_at"]),
            finished_at=datetime.fromisoformat(data["finished_at"]) if data.get("finished_at") else None,
        )


@dataclass
class Task:
    """Una tarea de ingeniería larga, con ciclo de vida propio por encima de
    uno o más turnos de `JarvisCore.think()`. Mutable a propósito:
    `AgentRuntime` la va actualizando incrementalmente a medida que corre.

    `model_usage` queda siempre vacío en esta fase — no existe todavía un
    Usage Tracker que lo pueda poblar honestamente. `files_changed` sí se
    infiere de verdad: cada `escribir_archivo` exitoso en `tool_calls`
    aporta su ruta. `test_results` ahora SÍ se puebla de verdad (Fase de
    Autonomous Engineering Loop): cada corrida real de `ejecutar_tests`
    dentro de la tarea agrega su resultado estructurado real.

    `plan` pasó de `list[str]` (nunca poblado por código real) a
    `Plan | None` (`app/agent/planner.py`) — migración retrocompatible:
    `from_dict` acepta tanto el `dict` nuevo como cualquier `list` vieja
    (incluida la lista vacía por defecto que tenía cualquier Task
    persistida antes de esta fase), cayendo a `None` en ese caso.
    """

    description: str
    task_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    status: TaskStatus = TaskStatus.PENDING
    plan: Plan | None = None
    current_step: str | None = None
    completed_steps: list[str] = field(default_factory=list)
    pending_steps: list[str] = field(default_factory=list)
    iterations: int = 0
    tool_calls: list[ToolCallRecord] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    files_changed: list[str] = field(default_factory=list)
    test_results: list[dict[str, Any]] = field(default_factory=list)
    # Log real de decisiones de RecoveryEngine tomadas durante la tarea
    # (`## 20`: task.recoveries) — cada entrada es la acción real decidida,
    # nunca inventada.
    recoveries: list[dict[str, Any]] = field(default_factory=list)
    # Último resultado real de VerificationEngine (`## 20`/`## 21`) — `None`
    # hasta que la tarea corre al menos una verificación real.
    verification: dict[str, Any] | None = None
    model_usage: dict[str, Any] = field(default_factory=dict)
    started_at: datetime | None = None
    updated_at: datetime | None = None
    completed_at: datetime | None = None
    cancellation_requested: bool = False
    # Sprint de Reliability (WAITING_INPUT): la pregunta real que la tool
    # `preguntar_usuario` hizo — `None` salvo mientras `status ==
    # WAITING_INPUT`. `AgentRuntime.provide_input()` la limpia al reanudar.
    pending_question: str | None = None

    def touch(self) -> None:
        self.updated_at = _now()

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "description": self.description,
            "status": self.status.value,
            "plan": self.plan.to_dict() if self.plan is not None else None,
            "current_step": self.current_step,
            "completed_steps": self.completed_steps,
            "pending_steps": self.pending_steps,
            "iterations": self.iterations,
            "tool_calls": [tc.to_dict() for tc in self.tool_calls],
            "errors": self.errors,
            "files_changed": self.files_changed,
            "test_results": self.test_results,
            "recoveries": self.recoveries,
            "verification": self.verification,
            "model_usage": self.model_usage,
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
            "cancellation_requested": self.cancellation_requested,
            "pending_question": self.pending_question,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Task:
        plan_raw = data.get("plan")
        # Retrocompatibilidad: cualquier Task persistida antes de esta fase
        # tiene `plan` como una lista (nunca poblada de verdad) — solo un
        # `dict` real (Plan.to_dict()) se reconstruye como Plan de verdad.
        plan = Plan.from_dict(plan_raw) if isinstance(plan_raw, dict) else None
        return cls(
            task_id=data["task_id"],
            description=data["description"],
            status=TaskStatus(data["status"]),
            plan=plan,
            current_step=data.get("current_step"),
            completed_steps=data.get("completed_steps", []),
            pending_steps=data.get("pending_steps", []),
            iterations=data.get("iterations", 0),
            tool_calls=[ToolCallRecord.from_dict(tc) for tc in data.get("tool_calls", [])],
            errors=data.get("errors", []),
            files_changed=data.get("files_changed", []),
            test_results=data.get("test_results", []),
            recoveries=data.get("recoveries", []),
            verification=data.get("verification"),
            model_usage=data.get("model_usage", {}),
            started_at=datetime.fromisoformat(data["started_at"]) if data.get("started_at") else None,
            updated_at=datetime.fromisoformat(data["updated_at"]) if data.get("updated_at") else None,
            completed_at=datetime.fromisoformat(data["completed_at"]) if data.get("completed_at") else None,
            cancellation_requested=data.get("cancellation_requested", False),
            pending_question=data.get("pending_question"),
        )
