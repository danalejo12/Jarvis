from __future__ import annotations

import asyncio
import contextlib
import re
import time
import unicodedata
from typing import Any

from app.agents.base import AgentResult, AgentStatus, BaseAgent, _now, result_timed
from app.agents.registry import AgentRegistry
from app.core.logging_setup import get_logger
from app.interfaces.tool import Tool

log = get_logger("agent_manager")

# Límite del historial en memoria: acotado a propósito (spec §5 "registrar
# actividad" sin dejar crecer la RAM indefinidamente).
_HISTORY_LIMIT = 200


class AgentBusyError(RuntimeError):
    """El agente ya tiene una ejecución en vuelo — no se permiten dos
    ejecuciones concurrentes del mismo agente (es el responsable de su
    propio `JarvisCore` fresco, dos a la vez sería dos cores peleando por
    los mismos hooks)."""


def _sin_tildes(texto: str) -> str:
    """Normaliza acentos/diacríticos (p. ej. "código"→"codigo") para que el
    solape léxico no falle por tildes en español."""
    return "".join(
        c for c in unicodedata.normalize("NFD", texto) if unicodedata.category(c) != "Mn"
    )


def _tokens(task: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", _sin_tildes(task).lower())


def _score(agent: BaseAgent, tokens: list[str]) -> int:
    """Heurística determinista de selección (PHASE 1). Sin LLM a propósito:
    sobre cataloga por solape léxico entre la tarea y la descripción/
    capacidades/tools del agente. PHASE 5 puede subirlo a `ModelRouter`."""
    puntos = 0
    desc = _sin_tildes(agent.description).lower()
    for token in tokens:
        if token in agent.capabilities:
            puntos += 3
        if token in agent.name.lower():
            puntos += 2
        if token in desc:
            puntos += 1
        if token in agent.permissions:
            puntos += 1
    return puntos


async def _silence(coro_or_task: Any) -> None:
    """Espera (o descarta) una tarea cancelada sin propagar `CancelledError`."""
    with contextlib.suppress(asyncio.CancelledError, asyncio.TimeoutError, BaseException):
        await coro_or_task


class AgentManager:
    """Controla el ciclo de vida de los agentes del `AgentRegistry` (spec
    PHASE 1): selección por tarea, ejecución con timeout/cancelación,
    registro de actividad y control de permisos.

    El manager NO ejecuta herramientas por sí mismo: delega en el agente
    (que a su vez usa `ToolRouter` + `PermissionManager`), agrega el
    control externo (tiempo, cancelación) y deja un `AgentResult` con
    evidencia. La autoridad final de permisos es el sistema de seguridad
    existente — acá solo se define qué tools le tocan a cada agente.
    """

    def __init__(self, registry: AgentRegistry, *, default_timeout_seconds: float = 300.0) -> None:
        self._registry = registry
        self._default_timeout_seconds = default_timeout_seconds
        self._inflight: dict[str, asyncio.Task[Any]] = {}
        self._history: list[dict[str, Any]] = []

    # --- selección ------------------------------------------------------

    def select(self, task: str) -> BaseAgent | None:
        """Devuelve el agente con mejor solape léxico para la tarea, o
        `None` si ninguno supera cero puntos (no forzar un agente que no
        encaja)."""
        tokens = _tokens(task)
        mejor: BaseAgent | None = None
        mejor_puntaje = 0
        for agent in self._registry.all():
            puntos = _score(agent, tokens)
            if puntos > mejor_puntaje:
                mejor = agent
                mejor_puntaje = puntos
        return mejor

    # --- permisos -------------------------------------------------------

    def permitted_tools(self, agent_id: str, tools: dict[str, Tool]) -> dict[str, Tool]:
        """Recorta un registro completo de tools al subconjunto que el
        agente puede usar (`AgentSpec.tool_names`)."""
        return self._registry.require(agent_id).permitted_tools(tools)

    # --- ejecución ------------------------------------------------------

    async def execute(
        self,
        agent_id: str,
        task: str,
        *,
        timeout_seconds: float | None = None,
    ) -> AgentResult:
        agent = self._registry.require(agent_id)
        if agent_id in self._inflight:
            raise AgentBusyError(f"El agente '{agent_id}' ya está ejecutando otra tarea.")

        started_at = _now()
        t0 = time.monotonic()
        limite = self._default_timeout_seconds if timeout_seconds is None else timeout_seconds
        aw: asyncio.Task[Any] = asyncio.create_task(agent.execute(task))
        self._inflight[agent_id] = aw
        try:
            result = await asyncio.wait_for(aw, timeout=limite)
        except asyncio.TimeoutError:
            log.warning("agente '%s' excedió el límite de %.1f s", agent_id, limite)
            await _silence(aw)
            result = result_timed(
                agent,
                AgentStatus.TIMEOUT,
                error=f"El agente '{agent_id}' excedió el límite de {limite:g} s.",
                started_at=started_at,
                finished_at=_now(),
            )
        except asyncio.CancelledError:
            await _silence(aw)
            result = result_timed(
                agent,
                AgentStatus.CANCELLED,
                error=f"El agente '{agent_id}' fue cancelado.",
                started_at=started_at,
                finished_at=_now(),
            )
        finally:
            self._inflight.pop(agent_id, None)
            duration = max(0.0, time.monotonic() - t0)
            self._record(agent, result, duration)
        return result

    def cancel(self, agent_id: str) -> bool:
        """Cancela la ejecución EN CURSO del agente (cancelación real del
        `asyncio.Task`, que propaga `CancelledError` a través de cualquier
        `await` en curso). Devuelve False si no había nada que cancelar."""
        aw = self._inflight.get(agent_id)
        if aw is None or aw.done():
            return False
        aw.cancel()
        return True

    def in_flight(self) -> list[str]:
        return [aid for aid, aw in self._inflight.items() if not aw.done()]

    # --- historial ------------------------------------------------------

    def history(self, limit: int = 50) -> list[dict[str, Any]]:
        return list(self._history[-limit:])

    def _record(self, agent: BaseAgent, result: AgentResult, duration: float) -> None:
        self._history.append(
            {
                "agent_id": agent.agent_id,
                "agent_name": agent.name,
                "status": result.status.value,
                "started_at": result.started_at.isoformat() if result.started_at else None,
                "duration_seconds": round(duration, 3),
                "error": result.error,
                "evidence": list(result.evidence),
            }
        )
        if len(self._history) > _HISTORY_LIMIT:
            self._history = self._history[-_HISTORY_LIMIT:]