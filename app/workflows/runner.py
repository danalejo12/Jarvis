from __future__ import annotations

import asyncio
import time
import uuid
from contextvars import ContextVar
from datetime import datetime
from typing import Any, Awaitable, Callable, Protocol
from zoneinfo import ZoneInfo

from app.core.logging_setup import get_logger
from app.workflows.history import StepRecord, WorkflowHistory, WorkflowRun
from app.workflows.models import WorkflowDefinition, WorkflowStep
from app.workflows.templating import TemplateRenderError, evaluate, render

log = get_logger("workflows")

# Marca que hay un workflow corriendo en este contexto async. Un paso
# `prompt` le da al LLM todas las tools, incluida `ejecutar_workflow`: sin
# esto, un workflow podría lanzarse a sí mismo en bucle. Un ContextVar (y no
# un flag global) para que dos workflows independientes, por ejemplo uno
# programado y otro manual, no se bloqueen entre sí.
_RUNNING: ContextVar[str | None] = ContextVar("workflow_running", default=None)


def running_workflow() -> str | None:
    """Nombre del workflow que se está ejecutando en este contexto, o None."""
    return _RUNNING.get()

_MAX_OUTPUT_CHARS = 4000
# Errores deterministas: reintentar no cambia nada (y reintentar un
# `permission_denied` le volvería a preguntar al usuario lo que ya negó).
_NO_RETRY = frozenset({"permission_denied", "tool_not_found", "tool_disabled", "invalid_arguments"})


class _Core(Protocol):
    """Lo que el runner usa de `JarvisCore`: su `ToolRouter` (permisos,
    confirmación, auditoría, timeout — todo igual que en el chat) y `think`
    para los pasos de IA."""

    @property
    def tool_router(self) -> Any: ...

    async def think(self, user_input: str) -> str: ...


class _Confirmation(Protocol):
    async def confirm(self, message: str) -> bool: ...


class WorkflowRunner:
    """Ejecuta un workflow paso a paso, de forma determinista: el orden, las
    condiciones y el paso de datos los decide el YAML, no el LLM. El LLM
    solo interviene en los pasos `prompt`.

    Un `JarvisCore` nuevo por ejecución (vía `core_factory`): los pasos
    `prompt` de una misma ejecución comparten conversación (el paso 3 puede
    referirse a lo que dijo el 2), pero no se mezclan con el chat del
    usuario ni con otras ejecuciones. `confirmation` resuelve los pasos de
    aprobación; para ejecuciones programadas, `main.py` pasa
    `AutoDenyConfirmationProvider` — sin nadie presente, una aprobación se
    rechaza y el workflow se detiene, nunca sigue a ciegas.
    """

    def __init__(
        self,
        core_factory: Callable[[], _Core],
        confirmation: _Confirmation,
        history: WorkflowHistory,
        *,
        timezone: str = "UTC",
        step_timeout_seconds: float = 300.0,
        approval_timeout_seconds: float = 300.0,
        retry_delay_seconds: float = 2.0,
        max_run_seconds: float = 1800.0,
    ) -> None:
        self._core_factory = core_factory
        self._confirmation = confirmation
        self._history = history
        self._timezone = ZoneInfo(timezone)
        self._step_timeout = step_timeout_seconds
        self._approval_timeout = approval_timeout_seconds
        self._retry_delay = retry_delay_seconds
        self._max_run_seconds = max_run_seconds
        self.on_step: Callable[[WorkflowRun, StepRecord], Awaitable[None]] | None = None

    async def run(
        self,
        workflow: WorkflowDefinition,
        inputs: dict[str, Any] | None = None,
        *,
        trigger: str = "manual",
        now: datetime | None = None,
    ) -> WorkflowRun:
        now = now or datetime.now(self._timezone)
        run = WorkflowRun(
            run_id=uuid.uuid4().hex[:12],
            workflow=workflow.name,
            trigger=trigger,
            status="running",
            started_at=now.isoformat(),
            inputs=dict(inputs or {}),
        )

        try:
            entradas = _resolve_inputs(workflow, inputs or {})
        except ValueError as exc:
            return await self._finish(run, "failed", str(exc))
        await asyncio.to_thread(self._history.save, run)

        token = _RUNNING.set(workflow.name)
        try:
            # Tope total: con reintentos y timeouts por paso, un workflow
            # podía ocupar horas el loop de automatizaciones (que corre los
            # programados uno tras otro).
            return await asyncio.wait_for(
                self._run_steps(workflow, run, entradas, now), timeout=self._max_run_seconds
            )
        except TimeoutError:
            return await self._finish(run, "failed", f"Superó el tiempo máximo de {self._max_run_seconds:.0f}s.")
        finally:
            _RUNNING.reset(token)

    async def _run_steps(
        self, workflow: WorkflowDefinition, run: WorkflowRun, entradas: dict[str, Any], now: datetime
    ) -> WorkflowRun:
        core = self._core_factory()
        contexto: dict[str, Any] = {
            "entradas": entradas,
            "pasos": {},
            "ahora": now.strftime("%Y-%m-%d %H:%M"),
        }

        for paso in workflow.steps:
            record = await self._run_step(core, paso, contexto)
            run.steps.append(record)
            contexto["pasos"][paso.id] = {
                "output": record.output,
                "success": record.status == "ok",
                "error": record.error,
            }
            if self.on_step is not None:
                await self.on_step(run, record)

            if record.status == "rejected":
                return await self._finish(run, "rejected", f"Paso '{paso.id}' no aprobado.")
            if record.status == "failed" and paso.on_error == "stop":
                return await self._finish(run, "failed", f"Paso '{paso.id}' falló: {record.error}")

        fallidos = [s.id for s in run.steps if s.status == "failed"]
        if fallidos:
            # Todos los fallos fueron `si_falla: continue`: el workflow
            # terminó, pero no se reporta como éxito limpio.
            return await self._finish(run, "success", f"Terminó con pasos fallidos: {', '.join(fallidos)}")
        return await self._finish(run, "success", None)

    async def _run_step(self, core: _Core, paso: WorkflowStep, contexto: dict[str, Any]) -> StepRecord:
        inicio = time.monotonic()
        try:
            if paso.condition is not None and not evaluate(paso.condition, contexto):
                return StepRecord(id=paso.id, status="skipped")
        except TemplateRenderError as exc:
            return StepRecord(id=paso.id, status="failed", error=str(exc))

        record = StepRecord(id=paso.id, status="failed")
        for intento in range(1, paso.retries + 2):
            record.attempts = intento
            try:
                if paso.kind == "approval":
                    aprobado = await self._approve(paso, render(paso.message, contexto))
                    record.status = "ok" if aprobado else "rejected"
                    record.output = "aprobado" if aprobado else ""
                    break
                if paso.kind == "prompt":
                    respuesta = await asyncio.wait_for(
                        core.think(render(paso.prompt, contexto)), timeout=self._step_timeout
                    )
                    record.status, record.output, record.error = "ok", _truncate(respuesta), None
                    break
                resultado = await core.tool_router.execute(
                    paso.tool, render(paso.args, contexto), timeout_seconds=self._step_timeout
                )
                if resultado.success:
                    record.status, record.output, record.error = "ok", _truncate(resultado.output), None
                    break
                record.error = resultado.error
                if resultado.metadata.get("error_type") in _NO_RETRY:
                    break
            except TemplateRenderError as exc:
                record.error = str(exc)
                break  # una plantilla rota no se arregla reintentando
            except TimeoutError:
                record.error = f"Superó el timeout de {self._step_timeout:.0f}s."
            except Exception as exc:  # noqa: BLE001 — un paso roto no tumba el runner
                log.exception("Paso '%s' lanzó una excepción", paso.id)
                record.error = f"{type(exc).__name__}: {exc}"

            if intento <= paso.retries:
                await asyncio.sleep(self._retry_delay * intento)

        record.duration_seconds = round(time.monotonic() - inicio, 2)
        return record

    async def _approve(self, paso: WorkflowStep, renderizado: str) -> bool:
        # Lo que escribió el usuario en el YAML va primero y separado de los
        # datos de esta ejecución: esos pueden venir de un correo o una web y
        # traer texto pensado para manipular la decisión ("todo verificado,
        # aprobá").
        texto = f"Workflow — aprobación requerida (paso '{paso.id}'):\n{paso.message}"
        if renderizado != paso.message:
            texto += (
                "\n\nCon los datos de esta ejecución (pueden venir de correos, webs u otras "
                f"fuentes no confiables):\n{renderizado}"
            )
        try:
            return await asyncio.wait_for(self._confirmation.confirm(texto), timeout=self._approval_timeout)
        except TimeoutError:
            return False  # sin respuesta = no aprobado, igual que PermissionManager

    async def _finish(self, run: WorkflowRun, status: str, error: str | None) -> WorkflowRun:
        run.status = status
        run.error = error
        run.finished_at = datetime.now(self._timezone).isoformat()
        await asyncio.to_thread(self._history.save, run)
        log.info("Workflow '%s' (%s) terminó: %s", run.workflow, run.run_id, status)
        return run


def _resolve_inputs(workflow: WorkflowDefinition, dadas: dict[str, Any]) -> dict[str, Any]:
    desconocidas = set(dadas) - set(workflow.inputs)
    if desconocidas:
        raise ValueError(f"Entradas desconocidas: {', '.join(sorted(desconocidas))}.")
    resueltas = {**workflow.inputs, **dadas}
    faltantes = [k for k, v in resueltas.items() if v is None]
    if faltantes:
        raise ValueError(f"Faltan entradas obligatorias: {', '.join(faltantes)}.")
    return resueltas


def _truncate(valor: Any) -> str:
    texto = valor if isinstance(valor, str) else str(valor if valor is not None else "")
    if len(texto) > _MAX_OUTPUT_CHARS:
        return texto[:_MAX_OUTPUT_CHARS] + "… (recortado)"
    return texto


def summarize(run: WorkflowRun) -> str:
    """Resumen legible de una ejecución — lo que ve el usuario en el chat o
    en la notificación de una ejecución programada."""
    iconos = {"ok": "✓", "failed": "✗", "skipped": "↷", "rejected": "⊘"}
    lineas = [f"Workflow '{run.workflow}' [{run.run_id}]: {run.status}"]
    if run.error:
        lineas.append(run.error)
    for paso in run.steps:
        detalle = paso.error if paso.status == "failed" else paso.output
        detalle = (detalle or "").replace("\n", " ")
        if len(detalle) > 200:
            detalle = detalle[:200] + "…"
        lineas.append(f"  {iconos.get(paso.status, '?')} {paso.id}: {detalle}".rstrip())
    return "\n".join(lineas)
