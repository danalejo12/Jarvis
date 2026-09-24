from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import StrEnum
from typing import Any

from app.agents.specs import AgentSpec
from app.interfaces.tool import Tool


def _now() -> datetime:
    return datetime.now(timezone.utc)


class AgentStatus(StrEnum):
    """Resultado final de una ejecución de agente. Complementa a
    `TaskStatus` (que describe el ciclo de vida *interno* de una tarea en
    `AgentRuntime`): este es el estado con el que el resto de JARVIS puede
    razonar sobre un agente sin acoplarse al runtime."""

    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    TIMEOUT = "timeout"


@dataclass(frozen=True)
class AgentResult:
    """Resultado verificable de una ejecución de agente.

    `evidence` son las pruebas concretas recogidas durante la ejecución
    (rutas de archivos modificados, resultados de tests) — nunca una
    declaración del modelo de que "terminó". Queda vacío cuando la
    ejecución no pudo producir evidencia (timeout/cancelación).
    """

    agent_id: str
    status: AgentStatus
    output: str = ""
    error: str | None = None
    evidence: tuple[str, ...] = field(default_factory=tuple)
    started_at: datetime | None = None
    finished_at: datetime | None = None
    duration_seconds: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "agent_id": self.agent_id,
            "status": self.status.value,
            "output": self.output,
            "error": self.error,
            "evidence": list(self.evidence),
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "finished_at": self.finished_at.isoformat() if self.finished_at else None,
            "duration_seconds": self.duration_seconds,
        }


class BaseAgent(ABC):
    """Contrato común de un agente de JARVIS (spec PHASE 1: Agent Foundation).

    No reemplaza a `AgentRuntime` ni a `JarvisCore` — los orquesta. Un
    agente describe *qué hace* (especialidad, tools que le corresponden,
    modelo preferido) y sabe *ejecutar* una tarea; la ejecución concreta la
    delega cada subclase al motor existente. La autoridad final de permisos
    sigue siendo `PermissionManager`/confirmación; `permissions` define
    el SUBCONJUNTO de tools con las que el agente puede operar.
    """

    def __init__(
        self,
        spec: AgentSpec,
        *,
        capabilities: frozenset[str] = frozenset(),
        model_hint: str | None = None,
    ) -> None:
        self._spec = spec
        self._capabilities = capabilities
        self._model_hint = model_hint

    @property
    def agent_id(self) -> str:
        return self._spec.id

    @property
    def name(self) -> str:
        return self._spec.name

    @property
    def description(self) -> str:
        return self._spec.description

    @property
    def system_prompt(self) -> str:
        return self._spec.system_prompt

    @property
    def capabilities(self) -> frozenset[str]:
        return self._capabilities

    @property
    def permissions(self) -> frozenset[str]:
        """Conjunto de nombres de tools que el agente puede usar. La
        intersección contra el registro real la hace `permitted_tools`."""
        return self._spec.tool_names

    @property
    def model_requirements(self) -> str:
        """Pista para `ModelRouter` (p. ej. "vision", "reasoning", "fast").
        "default" en agentes que no exigen un perfil especial."""
        return self._model_hint or "default"

    def permitted_tools(self, tools: dict[str, Tool]) -> dict[str, Tool]:
        """Interés del agente sobre un registro completo de tools: solo las
        que su `AgentSpec.tool_names` permite. Un agente nunca recibe una
        tool fuera de su especialidad, ni siquiera si está en el registro."""
        return {name: tool for name, tool in tools.items() if name in self.permissions}

    @abstractmethod
    async def execute(self, task: str, **kwargs: Any) -> AgentResult:
        """Ejecuta la tarea y devuelve un `AgentResult` con evidencia real."""


def result_timed(
    agent: BaseAgent,
    status: AgentStatus,
    *,
    output: str = "",
    error: str | None = None,
    evidence: tuple[str, ...] = (),
    started_at: datetime,
    finished_at: datetime,
) -> AgentResult:
    duration = None
    if started_at is not None and finished_at is not None:
        duration = max(0.0, (finished_at - started_at).total_seconds())
    return AgentResult(
        agent_id=agent.agent_id,
        status=status,
        output=output,
        error=error,
        evidence=evidence,
        started_at=started_at,
        finished_at=finished_at,
        duration_seconds=duration,
    )