from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone
from typing import Any, Callable

from app.agent.error_analyzer import ErrorAnalyzer
from app.agent.llm_planning import check_step, draft_plan, step_prompt
from app.agent.planner import Plan, PlanStep, PlanStepStatus, Planner
from app.agent.recovery import RecoveryAction, RecoveryEngine
from app.agent.store import TaskStore
from app.agent.task import Task, TaskStatus, ToolCallRecord
from app.agent.verification import VerificationEngine
from app.ai.jarvis_core import JarvisCore
from app.application.events import Event, EventBus
from app.core.logging_setup import get_logger
from app.interfaces.llm_provider import LLMProvider

log = get_logger("agent_runtime")

# Título del paso que vuelve a correr los tests después de una corrección
# (`Planner._debug_fix_verify_plan`) — es el punto donde `AgentRuntime`
# decide, con evidencia real, si hace falta otro ciclo de recuperación.
_RETEST_STEP_TITLE = "Volver a ejecutar tests"


def _now() -> datetime:
    return datetime.now(timezone.utc)


class LoopDetectedError(Exception):
    """Se corta el intento en curso — ver `AgentRuntime._detect_loop`."""


class WaitingForInputError(Exception):
    """Se corta el turno en curso porque la tool real `preguntar_usuario`
    se ejecutó — ver `AgentRuntime._wire_hooks`/`provide_input`
    (`WAITING_INPUT`, sprint de Reliability). Mismo patrón que
    `LoopDetectedError`: una excepción real que interrumpe
    `core.think()` en el punto exacto donde ocurrió, nunca un estado
    inventado después del hecho."""

    def __init__(self, question: str) -> None:
        self.question = question
        super().__init__(question)


class AgentRuntime:
    """Ciclo de vida de una `Task` de ingeniería, por encima de uno o más
    turnos de `JarvisCore.think()`. No reemplaza a `JarvisCore` — lo
    orquesta: cada intento corre sobre un `JarvisCore` fresco (`core_factory`,
    mismo patrón que `_automation_core_factory` en `main.py`) para no
    contaminar el historial de la sesión interactiva ni pelear por los
    callbacks `on_tool_start`/`on_tool_finished`/`on_confirmation_*`
    (son un único callback cada uno, no una lista de suscriptores).

    `AgentRuntime` es el único dueño de la ejecución (`## 20` de la fase
    Autonomous Engineering Loop) — no existe un segundo TaskManager.
    Cada `Task` corre siguiendo su `Plan` (`Planner`, `## 5`/`## 6`): un
    plan genérico de un único paso preserva exactamente el comportamiento
    anterior (un turno de `core.think()`); el plan real
    inspect→discover→run→analyze→fix→retest→verify es donde entra en
    juego `ErrorAnalyzer`/`RecoveryEngine`/`VerificationEngine`, siempre
    con evidencia real (resultados reales de `ejecutar_tests`, nunca el
    LLM declarando por su cuenta que terminó).
    """

    def __init__(
        self,
        core_factory: Callable[[], JarvisCore],
        event_bus: EventBus,
        store: TaskStore | None = None,
        *,
        max_retries: int = 3,
        task_timeout_seconds: float = 300.0,
        loop_detection_threshold: int = 3,
        planner: Planner | None = None,
        error_analyzer: ErrorAnalyzer | None = None,
        recovery_engine: RecoveryEngine | None = None,
        verification_engine: VerificationEngine | None = None,
        llm: LLMProvider | Callable[[], LLMProvider] | None = None,
    ) -> None:
        self._core_factory = core_factory
        self._events = event_bus
        self._store = store
        self._max_retries = max_retries
        self._task_timeout_seconds = task_timeout_seconds
        self._loop_detection_threshold = loop_detection_threshold
        self._planner = planner or Planner()
        self._error_analyzer = error_analyzer or ErrorAnalyzer()
        self._recovery = recovery_engine or RecoveryEngine()
        self._verification = verification_engine or VerificationEngine()
        # Opcional: con un LLM, las solicitudes generales se planifican en
        # pasos con criterio de terminado y cada paso se verifica.
        # Puede ser una fábrica (se arma perezosamente la primera vez).
        self._llm_source = llm
        self._llm_cache: LLMProvider | None = None
        self._tasks: dict[str, Task] = {}
        self._running: dict[str, asyncio.Task] = {}

    # --- ciclo de vida público ------------------------------------------

    def create_task(self, description: str) -> Task:
        task = Task(description=description)
        task.plan = self._planner.create_plan(description)
        self._sync_pending_steps(task)
        self._tasks[task.task_id] = task
        self._save(task)
        self._publish("task.created", task)
        self._publish("plan.created", task, goal=task.plan.goal, steps=len(task.plan.steps))
        return task

    def get_task(self, task_id: str) -> Task | None:
        return self._tasks.get(task_id)

    def list_tasks(self) -> list[Task]:
        return list(self._tasks.values())

    def cancel_task(self, task_id: str) -> bool:
        """Cancela una tarea EN CURSO de verdad: cancela el `asyncio.Task`
        real que la está corriendo, lo que propaga `CancelledError` a
        través de cualquier `await` en curso (incluido, gracias a
        `RunCommandTool`, hasta un subproceso real).

        Una tarea en `WAITING_INPUT` no tiene ninguna corrutina activa que
        cancelar (`_run_guarded` ya terminó su corrida y se sacó de
        `self._running` al pausarse) — sin este caso especial, pedir
        cancelar ahí no hacía nada y la tarea quedaba huérfana para
        siempre, esperando una respuesta que nunca iba a llegar."""
        running = self._running.get(task_id)
        if running is not None and not running.done():
            task = self._tasks.get(task_id)
            if task is not None:
                task.cancellation_requested = True
                self._save(task)
            running.cancel()
            return True

        task = self._tasks.get(task_id)
        if task is not None and task.status == TaskStatus.WAITING_INPUT:
            task.cancellation_requested = True
            task.pending_question = None
            self._finish(task, TaskStatus.CANCELLED)
            self._publish("task.cancelled", task)
            return True
        return False

    async def run_task(self, task: Task) -> Task:
        """Corre una tarea hasta que termina (`COMPLETED`/`FAILED`), se
        cancela (`CANCELLED`) o se pausa esperando al usuario
        (`WAITING_INPUT` — ver `provide_input`). El caller es responsable de
        envolver esta corrutina en un `asyncio.Task` propio si quiere poder
        cancelarla desde afuera (`asyncio.create_task(runtime.run_task(task))`) —
        `_run_guarded` se registra a sí misma en `self._running` leyendo
        `asyncio.current_task()`, así que funciona sin que el caller le pase
        nada extra."""
        self._tasks[task.task_id] = task

        if task.plan is None:
            task.plan = self._planner.create_plan(task.description)
            self._sync_pending_steps(task)

        await self._maybe_llm_plan(task)
        task.started_at = _now()
        task.touch()
        self._save(task)
        self._publish("task.started", task)

        await self._run_guarded(task)
        return task

    def provide_input(self, task_id: str, text: str) -> bool:
        """Reanuda una `Task` real en `WAITING_INPUT` con la respuesta real
        del usuario (`## WAITING_INPUT`, sprint de Reliability) — nunca la
        deja colgada indefinidamente en un estado ambiguo tipo `PAUSED`.
        Devuelve `False` sin efecto si la tarea no existe o no estaba
        esperando input de verdad (nunca revive una tarea ya terminada)."""
        task = self._tasks.get(task_id)
        if task is None or task.status != TaskStatus.WAITING_INPUT:
            return False
        plan = task.plan
        step = plan.current_step if plan is not None else None
        if step is None:
            return False
        respuesta = text.strip()
        if not respuesta:
            return False

        pregunta = task.pending_question
        step.description = (
            f"{step.description}\n\nLe preguntaste al usuario: {pregunta!r}. "
            f"Esta es su respuesta real: {respuesta!r}. Continuá la tarea usándola — "
            "no vuelvas a preguntar lo mismo."
        )
        # `next_ready_step()` solo reconsidera pasos PENDING/READY/BLOCKED —
        # el paso pausado quedó en RUNNING (`_run_step`), así que sin esto
        # `_run_plan` nunca lo volvería a encontrar y la tarea terminaría
        # marcada FAILED por "quedaron pasos sin resolver" en vez de
        # retomarse de verdad. Sus dependencias ya están COMPLETED (ya
        # había arrancado antes), así que vuelve a quedar READY de inmediato.
        step.status = PlanStepStatus.PENDING
        task.pending_question = None
        self._set_status(task, TaskStatus.EXECUTING)
        self._publish("task.input_received", task, text=respuesta)
        asyncio.ensure_future(self._run_guarded(task))
        return True

    async def _run_guarded(self, task: Task) -> None:
        """Envuelve una corrida (inicial o reanudada tras `WAITING_INPUT`)
        con el timeout/cancelación real de siempre — único lugar que
        registra la tarea en `self._running`, para que `cancel_task`
        funcione igual sin importar si es la primera corrida o una
        reanudación."""
        current = asyncio.current_task()
        if current is not None:
            self._running[task.task_id] = current

        try:
            await asyncio.wait_for(self._run_plan(task), timeout=self._task_timeout_seconds)
        except TimeoutError:
            task.errors.append(f"La tarea superó el timeout de {self._task_timeout_seconds}s.")
            self._finish(task, TaskStatus.FAILED)
            self._publish("task.timeout", task)
            self._publish("task.failed", task, reason="timeout")
        except asyncio.CancelledError:
            self._finish(task, TaskStatus.CANCELLED)
            self._publish("task.cancelled", task)
            raise
        finally:
            self._running.pop(task.task_id, None)

    # --- ejecución guiada por el plan --------------------------------------

    async def _run_plan(self, task: Task) -> None:
        plan = task.plan
        assert plan is not None  # ver run_task: siempre se asegura antes de llegar acá
        plan.status = "running"

        while True:
            step = plan.next_ready_step()
            self._sync_pending_steps(task)
            if step is None:
                break

            task.current_step = step.title
            step.status = PlanStepStatus.RUNNING
            task.touch()
            self._save(task)
            self._publish("plan.step_started", task, step_id=step.id, title=step.title)

            outcome = await self._run_step(task, plan, step)
            if outcome == "waiting":
                # Tarea pausada de verdad (WAITING_INPUT) — `provide_input()`
                # la retoma más tarde reabriendo este mismo paso. No es un
                # fallo ni una finalización: `_run_plan` simplemente termina
                # esta corrida, dejando el status real que puso `_run_step`.
                return
            if outcome == "abort":
                plan.status = "failed"
                self._finish(task, TaskStatus.FAILED)
                reason = step.error or (task.errors[-1] if task.errors else "desconocido")
                self._publish("task.failed", task, reason=reason)
                return

        if not plan.is_complete():
            plan.status = "failed"
            self._finish(task, TaskStatus.FAILED)
            reason = "El plan no pudo completarse — quedaron pasos bloqueados o sin resolver."
            task.errors.append(reason)
            self._publish("task.failed", task, reason=reason)
            return

        plan.status = "completed"
        task.current_step = None

        if self._verification.applies_to(plan):
            self._publish("verification.started", task)
            result = self._verification.verify(task)
            task.verification = result.to_dict()
            task.touch()
            self._save(task)
            self._publish("verification.completed", task, verified=result.verified, reason=result.reason)
            if not result.verified:
                task.errors.append(result.reason)
                self._finish(task, TaskStatus.FAILED)
                self._publish("task.failed", task, reason=result.reason)
                return

        self._finish(task, TaskStatus.COMPLETED)
        self._publish("task.completed", task)

    async def _run_step(self, task: Task, plan: Plan, step: PlanStep) -> str:
        """Ejecuta un paso hasta que se resuelve. Devuelve `"ok"` si el
        plan puede seguir corriendo (el paso terminó bien, o un ciclo de
        recuperación real lo reabrió para reintentarlo), `"abort"` si hay
        que terminar la tarea ahora (loop detectado, límite de intentos,
        o `RecoveryEngine` decidió ABORT/ASK_CONFIRMATION)."""
        while True:
            step.attempts += 1
            task.iterations += 1
            task.touch()
            self._save(task)

            try:
                core = self._core_factory()
            except Exception as exc:  # noqa: BLE001 — un core mal configurado es un fallo de la tarea, no un crash
                task.errors.append(f"No se pudo preparar el entorno de la tarea: {exc}")
                self._save(task)
                if self._check_loop_or_retries(task, step):
                    step.status = PlanStepStatus.FAILED
                    step.error = task.errors[-1]
                    self._publish("plan.step_failed", task, step_id=step.id, error=step.error)
                    return "abort"
                continue

            self._wire_hooks(core, task)
            self._set_status(task, TaskStatus.EXECUTING)
            primera_tool = len(task.tool_calls)
            # Cada paso corre en un core fresco: en planes de varios pasos se le
            # pasa el objetivo y lo que hicieron los pasos anteriores.
            instruccion = step_prompt(plan, step) if step.done_when or len(plan.steps) > 1 else step.description

            try:
                response = await core.think(instruccion)
            except WaitingForInputError as exc:
                task.pending_question = exc.question
                self._save(task)
                self._set_status(task, TaskStatus.WAITING_INPUT)
                self._publish("task.waiting_input", task, question=exc.question)
                return "waiting"
            except LoopDetectedError as exc:
                task.errors.append(str(exc))
                step.status = PlanStepStatus.FAILED
                step.error = str(exc)
                self._save(task)
                self._publish("task.loop_detected", task, reason=str(exc))
                self._publish("plan.step_failed", task, step_id=step.id, error=str(exc))
                return "abort"
            except Exception as exc:  # noqa: BLE001 — cualquier fallo del turno se registra y se reintenta
                task.errors.append(str(exc))
                self._save(task)
                if self._check_loop_or_retries(task, step):
                    step.status = PlanStepStatus.FAILED
                    step.error = task.errors[-1]
                    self._publish("plan.step_failed", task, step_id=step.id, error=step.error)
                    return "abort"
                continue

            step.result = response

            llm = self._resolve_llm() if step.done_when else None
            if llm is not None:
                evidencia = [r.result for r in task.tool_calls[primera_tool:] if r.result]
                revision = await check_step(llm, plan, step, response, evidencia)
                self._publish("plan.step_checked", task, step_id=step.id, ok=revision.ok, reason=revision.reason)
                if not revision.ok:
                    step.error = revision.reason
                    task.errors.append(f"Paso '{step.title}' sin cumplir: {revision.reason}")
                    self._save(task)
                    if self._check_loop_or_retries(task, step):
                        step.status = PlanStepStatus.FAILED
                        self._publish("plan.step_failed", task, step_id=step.id, error=step.error)
                        return "abort"
                    continue
                step.error = None

            if step.title == _RETEST_STEP_TITLE and self._retest_shows_failures(task):
                recovered = await self._recover_from_failed_retest(task, plan, step)
                if recovered == "abort":
                    return "abort"
                # RETRY/FIX/REPLAN reabrieron pasos anteriores (incluido
                # este mismo) a PENDING — el paso actual NO se marca
                # COMPLETED, `_run_plan` vuelve a pedir el próximo paso
                # listo (que ahora es el de corrección, no éste).
                return "ok"

            step.status = PlanStepStatus.COMPLETED
            if step.title not in task.completed_steps:
                task.completed_steps.append(step.title)
            task.touch()
            self._save(task)
            self._publish("plan.step_completed", task, step_id=step.id, title=step.title)
            return "ok"

    def _resolve_llm(self) -> LLMProvider | None:
        if self._llm_cache is None and self._llm_source is not None:
            if isinstance(self._llm_source, LLMProvider):
                self._llm_cache = self._llm_source
            else:
                try:
                    self._llm_cache = self._llm_source()
                except Exception:  # noqa: BLE001 — sin LLM se degrada al plan de un paso
                    log.warning("No se pudo preparar el LLM de planificación", exc_info=True)
                    self._llm_source = None
        return self._llm_cache

    async def _maybe_llm_plan(self, task: Task) -> None:
        """Reemplaza el plan genérico de UN paso (solicitudes que no son
        corregir/construir código) por un plan del LLM con criterios de
        terminado. Solo antes de empezar: nunca replanifica una tarea en curso."""
        plan = task.plan
        if self._llm_source is None or plan is None or task.started_at is not None:
            return
        if len(plan.steps) != 1 or plan.steps[0].attempts or plan.steps[0].done_when:
            return
        if plan.steps[0].description != task.description:
            return  # plan determinístico real (debug/build), no el genérico
        llm = self._resolve_llm()
        if llm is None:
            return
        nuevo = await draft_plan(llm, task.description)
        if nuevo is None:
            return
        task.plan = nuevo
        self._sync_pending_steps(task)
        self._save(task)
        self._publish("plan.created", task, goal=nuevo.goal, steps=len(nuevo.steps))

    def _check_loop_or_retries(self, task: Task, step: PlanStep) -> bool:
        """Devuelve `True` si hay que abortar el paso (loop detectado o
        límite de intentos alcanzado para ESTE paso), `False` si
        corresponde reintentarlo."""
        loop_reason = self._detect_loop(task)
        if loop_reason is not None:
            self._publish("task.loop_detected", task, reason=loop_reason)
            return True
        if step.attempts >= self._max_retries:
            return True
        self._publish("task.retrying", task, attempt=step.attempts, error=task.errors[-1] if task.errors else "")
        return False

    # --- ciclo de recuperación real (ErrorAnalyzer + RecoveryEngine) -------

    def _retest_shows_failures(self, task: Task) -> bool:
        if not task.test_results:
            return False
        ultimo = task.test_results[-1]
        return ultimo.get("success") is not True or ultimo.get("failed") not in (0, None)

    async def _recover_from_failed_retest(self, task: Task, plan: Plan, retest_step: PlanStep) -> str:
        fix_step = plan.step_by_id(retest_step.dependencies[0]) if retest_step.dependencies else None
        if fix_step is None:
            # Estructura de plan inesperada (no debería pasar con el
            # template real del Planner) — no hay a qué paso atribuir la
            # corrección, se aborta con evidencia honesta en vez de adivinar.
            retest_step.status = PlanStepStatus.FAILED
            retest_step.error = "No se encontró el paso de corrección asociado al re-test."
            self._publish("plan.step_failed", task, step_id=retest_step.id, error=retest_step.error)
            return "abort"

        analyses = self._error_analyzer.analyze_test_result(task.test_results[-1])
        self._publish(
            "error.detected", task, step_id=retest_step.id,
            failures=(task.test_results[-1].get("failed") or 0),
        )
        for a in analyses:
            self._publish(
                "error.analyzed", task,
                error_type=a.error_type, root_cause=a.root_cause, confidence=a.confidence,
                affected_files=a.affected_files, affected_tests=a.affected_tests,
            )

        self._publish("recovery.started", task, step_id=fix_step.id)
        decision = self._recovery.decide(fix_step, analyses)
        self._publish("recovery.attempted", task, action=decision.action.value, reason=decision.reason)
        task.recoveries.append(
            {
                "action": decision.action.value,
                "reason": decision.reason,
                "step_id": fix_step.id,
                "attempt": fix_step.attempts,
            }
        )
        task.touch()
        self._save(task)

        if decision.action in (RecoveryAction.ABORT, RecoveryAction.ASK_CONFIRMATION):
            # ASK_CONFIRMATION todavía no tiene un canal real hacia
            # ConfirmationProvider para "el cambio es demasiado amplio,
            # ¿seguimos?" — inventar esa confirmación acá sería simular
            # una interacción con el usuario que no ocurrió de verdad.
            # Se aborta con la razón real en vez de fabricar una respuesta.
            retest_step.status = PlanStepStatus.FAILED
            retest_step.error = decision.reason
            self._publish("plan.step_failed", task, step_id=retest_step.id, error=decision.reason)
            self._publish("recovery.completed", task, action=decision.action.value, outcome="abort")
            return "abort"

        if decision.action == RecoveryAction.FIX:
            fix_step.description = decision.instruction or fix_step.description
        elif decision.action == RecoveryAction.REPLAN:
            self._planner.insert_steps_before(plan, fix_step.id, decision.investigation_steps)
            self._publish("plan.updated", task, reason="replan", step_id=fix_step.id)
        # RETRY: no hace falta mutar la descripción, solo reabrir el ciclo.

        fix_step.status = PlanStepStatus.PENDING
        fix_step.error = None
        retest_step.status = PlanStepStatus.PENDING
        retest_step.error = None
        self._sync_pending_steps(task)
        task.touch()
        self._save(task)
        self._publish("recovery.completed", task, action=decision.action.value, outcome="reopened")
        return "ok"

    # --- hooks sobre el JarvisCore fresco de este intento -------------------

    def _wire_hooks(self, core: JarvisCore, task: Task) -> None:
        async def _on_tool_start(tool_name: str, parameters: dict[str, Any]) -> None:
            task.tool_calls.append(ToolCallRecord(tool=tool_name, parameters=parameters))
            task.current_step = f"Ejecutando '{tool_name}'"
            task.touch()
            self._save(task)
            self._publish("task.tool_started", task, tool=tool_name, parameters=parameters)

        async def _on_tool_finished(tool_name: str, success: bool, result: str) -> None:
            for record in reversed(task.tool_calls):
                if record.tool == tool_name and record.finished_at is None:
                    record.success = success
                    record.result = result
                    record.finished_at = _now()
                    if success and tool_name == "escribir_archivo":
                        ruta = record.parameters.get("ruta")
                        if ruta and ruta not in task.files_changed:
                            task.files_changed.append(ruta)
                    if tool_name == "ejecutar_tests":
                        self._record_test_result(task, record)
                    break
            task.touch()
            self._save(task)
            self._publish("task.tool_finished", task, tool=tool_name, success=success, result=result)

            if tool_name == "preguntar_usuario" and success:
                raise WaitingForInputError(result)

            loop_reason = self._detect_loop(task)
            if loop_reason is not None:
                raise LoopDetectedError(loop_reason)

        async def _on_confirmation_pending(tool_name: str, parameters: dict[str, Any]) -> None:
            self._set_status(task, TaskStatus.WAITING_CONFIRMATION)
            self._publish("task.confirmation_pending", task, tool=tool_name, parameters=parameters)

        async def _on_confirmation_resolved(tool_name: str, authorized: bool) -> None:
            self._publish("task.confirmation_resolved", task, tool=tool_name, authorized=authorized)
            self._set_status(task, TaskStatus.EXECUTING)

        core.on_tool_start = _on_tool_start
        core.on_tool_finished = _on_tool_finished
        core.on_confirmation_pending = _on_confirmation_pending
        core.on_confirmation_resolved = _on_confirmation_resolved

    def _record_test_result(self, task: Task, record: ToolCallRecord) -> None:
        """Se llama solo para la tool real `ejecutar_tests`. Solo la
        operación `run` produce un resultado real de corrida (`discover`
        no ejecuta nada) — se parsea el JSON real que devolvió la tool
        (nunca inventado) y se agrega a `task.test_results`."""
        if record.parameters.get("operacion") != "run" or not record.result:
            return
        try:
            data = json.loads(record.result)
        except (TypeError, ValueError):
            return
        if isinstance(data, dict) and "passed" in data and "failed" in data:
            task.test_results.append(data)

    # --- detección de loops --------------------------------------------------

    def _detect_loop(self, task: Task) -> str | None:
        """Dos señales, ambas sobre lo ya registrado en la tarea — nunca
        inventadas: (1) mismo tool+parámetros+resultado repetido N veces;
        (2) mismo error repetido en los últimos N intentos sin progreso."""
        counts: dict[tuple[str, str, str], int] = {}
        for record in task.tool_calls:
            if record.finished_at is None:
                continue
            key = (record.tool, json.dumps(record.parameters, sort_keys=True, default=str), record.result or "")
            counts[key] = counts.get(key, 0) + 1
            if counts[key] >= self._loop_detection_threshold:
                return (
                    f"La tool '{record.tool}' se ejecutó {counts[key]} veces con los mismos "
                    f"parámetros y el mismo resultado, sin progreso."
                )

        if len(task.errors) >= self._loop_detection_threshold:
            ultimos = task.errors[-self._loop_detection_threshold:]
            if len(set(ultimos)) == 1:
                return (
                    f"El mismo error se repitió {self._loop_detection_threshold} veces "
                    f"seguidas sin progreso: {ultimos[0]}"
                )
        return None

    # --- estado / eventos / persistencia --------------------------------

    def _sync_pending_steps(self, task: Task) -> None:
        if task.plan is None:
            return
        task.pending_steps = [
            s.title
            for s in task.plan.steps
            if s.status in (PlanStepStatus.PENDING, PlanStepStatus.READY, PlanStepStatus.BLOCKED)
        ]

    def _set_status(self, task: Task, status: TaskStatus) -> None:
        task.status = status
        task.touch()
        self._save(task)
        self._publish("task.state_changed", task)

    def _finish(self, task: Task, status: TaskStatus) -> None:
        task.status = status
        task.completed_at = _now()
        task.touch()
        self._save(task)

    def _save(self, task: Task) -> None:
        if self._store is not None:
            try:
                self._store.save(task)
            except OSError:
                log.warning("No se pudo persistir la tarea '%s'.", task.task_id, exc_info=True)

    def _publish(self, event_type: str, task: Task, **extra: Any) -> None:
        payload = {"task_id": task.task_id, "status": task.status.value, **extra}
        self._events.publish(Event(event_type, payload))
