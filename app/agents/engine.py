from __future__ import annotations

import asyncio
import re
import time
from typing import Any, Callable

from app.agent.runtime import AgentRuntime
from app.agents.base import AgentResult, AgentStatus, BaseAgent, _now, result_timed
from app.agents.specs import AgentSpec

# El punto exacto donde `RuntimeAgent` mapea el estado de `AgentRuntime` al
# resultado de agente: COMPLETED es sí y solo sí el runtime llegó a
# `task.completed` con evidencia real (tests/files_changed/verification).
_RUNTIME_STATUS_MAP = {
    "completed": AgentStatus.COMPLETED,
    "failed": AgentStatus.FAILED,
    "cancelled": AgentStatus.CANCELLED,
    "timeout": AgentStatus.TIMEOUT,
}


class RuntimeAgent(BaseAgent):
    """Agente concreto que ejecuta sobre el `AgentRuntime` existente
    (`app/agent/runtime.py`): planner → ejecución → recovery → verificación,
    con evidencia real recogida en la `Task`.

    El runtime se construye bajo demanda (`runtime_factory`) en lugar de en
    el `__init__`: registrar un agente no debe exigir providers de LLM,
    base de datos ni EventBus — eso se arma recién cuando el agente ejecuta.
    `runtime_factory` recibe el propio agente para poder recortar las tools
    a `permitted_tools()` y armar un `JarvisCore` con esa vista.
    """

    def __init__(
        self,
        spec: AgentSpec,
        runtime_factory: Callable[[BaseAgent], AgentRuntime],
        *,
        capabilities: frozenset[str] = frozenset(),
        model_hint: str | None = None,
    ) -> None:
        super().__init__(spec, capabilities=capabilities, model_hint=model_hint)
        self._runtime_factory = runtime_factory

    async def execute(self, task: str, **kwargs: Any) -> AgentResult:
        timeout_seconds = kwargs.get("timeout_seconds")
        runtime = self._runtime_factory(self)
        started_at = _now()
        t0 = time.monotonic()
        task_obj = runtime.create_task(task)
        try:
            if timeout_seconds is not None:
                done = await asyncio.wait_for(runtime.run_task(task_obj), timeout=timeout_seconds)
            else:
                done = await runtime.run_task(task_obj)
        except asyncio.TimeoutError:
            return result_timed(
                self,
                AgentStatus.TIMEOUT,
                output="",
                error=f"El agente excedió el límite de {timeout_seconds or 'n/d'} s.",
                started_at=started_at,
                finished_at=_now(),
            )
        finished_at = _now()
        status = _RUNTIME_STATUS_MAP.get(str(done.status.value), AgentStatus.FAILED)
        evidence = tuple(getattr(done, "files_changed", None) or ())
        test_results = getattr(done, "test_results", None) or []
        if test_results:
            evidence = evidence + (f"tests_ok={len(test_results)}",)
        return result_timed(
            self,
            status,
            output=getattr(done, "verification", None)
            and _render_verification(done.verification)
            or f"Estado final: {done.status.value}",
            error="\n".join(getattr(done, "errors", None) or []) if status is AgentStatus.FAILED else None,
            evidence=evidence,
            started_at=started_at,
            finished_at=finished_at,
        )


def _render_verification(verification: dict[str, Any]) -> str:
    try:
        import json

        resumen = verification.get("resumen", verification.get("summary", "verificado"))
        return f"Verificado: {resumen}"
    except Exception:
        return "Verificado"