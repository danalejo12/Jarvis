from __future__ import annotations

import asyncio
from datetime import datetime
from zoneinfo import ZoneInfo
from typing import Awaitable, Callable

from app.ai.jarvis_core import JarvisCore
from app.automation.models import Automation
from app.automation.storage import list_automations, save_automation
from app.automation.triggers import is_due
from app.core.logging_setup import get_logger
from app.memory.vault import ObsidianVault
from app.workflows.history import WorkflowRun
from app.workflows.runner import summarize
from app.workflows.scheduler import WorkflowScheduler

log = get_logger("automation")

_DIAS_ES = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")

DEFAULT_CHECK_INTERVAL_SECONDS = 30


class AutomationEngine:
    """Revisa periódicamente las automatizaciones guardadas en el vault
    (`Automatizaciones/`) y ejecuta las que les toque correr.

    Cada ejecución usa un `JarvisCore` nuevo (via `core_factory`) con su
    propio `ConversationContext` — las automatizaciones no comparten
    historial entre sí ni con la conversación en vivo del usuario. El
    `core_factory` que le pase `main.py` usa `AutoDenyConfirmationProvider`:
    si una automatización intenta algo que requiere confirmación, se niega
    sola en vez de quedarse esperando a un usuario que no está ahí.

    `on_result` es público y mutable a propósito: quien construye el engine
    (ej. `JarvisWindow`) a veces todavía no existe del todo cuando se arma el
    engine, así que lo conecta después en vez de pasarlo al constructor.
    """

    def __init__(
        self,
        vault: ObsidianVault,
        core_factory: Callable[[], JarvisCore],
        check_interval_seconds: int = DEFAULT_CHECK_INTERVAL_SECONDS,
        on_result: Callable[[Automation, str], Awaitable[None]] | None = None,
        run_on_first_check: bool = True,
        timezone: str = "UTC",
        workflow_scheduler: WorkflowScheduler | None = None,
    ) -> None:
        self._vault = vault
        self._core_factory = core_factory
        self._check_interval = check_interval_seconds
        self.on_result = on_result
        # Ver el docstring de `is_due` (app/automation/triggers.py):
        # controla si una automatización que nunca corrió se "pone al día"
        # apenas JARVIS arranca/la revisa por primera vez, o espera a su
        # próxima ocurrencia normal (default True, no cambia el
        # comportamiento histórico salvo que se configure explícitamente).
        self._run_on_first_check = run_on_first_check
        self._timezone = ZoneInfo(timezone)
        # Los workflows programados (`app/workflows/`) se revisan en el mismo
        # ciclo: un solo loop en segundo plano, no dos compitiendo.
        self._workflow_scheduler = workflow_scheduler
        if workflow_scheduler is not None:
            workflow_scheduler.on_result = self._notify_workflow_result

    async def run_forever(self) -> None:
        while True:
            await self.check_once()
            await asyncio.sleep(self._check_interval)

    async def check_once(self, now: datetime | None = None) -> None:
        """Revisa todas las automatizaciones y ejecuta las que les toque.
        Expuesto por separado de `run_forever` para poder probarlo/forzarlo
        sin esperar al intervalo."""
        now = now or datetime.now(self._timezone)
        for automation in await asyncio.to_thread(list_automations, self._vault):
            if not automation.enabled:
                continue

            last_run = datetime.fromisoformat(automation.last_run) if automation.last_run else None
            if last_run is not None and now.tzinfo is not None and last_run.tzinfo is None:
                last_run = last_run.replace(tzinfo=self._timezone)
            try:
                due = is_due(automation.trigger, last_run, now, run_on_first_check=self._run_on_first_check)
            except ValueError:
                log.warning(
                    "Automatización '%s' tiene un trigger inválido: '%s' — se ignora.",
                    automation.name,
                    automation.trigger,
                )
                continue

            if due:
                await self._run(automation, now)

        if self._workflow_scheduler is not None:
            try:
                await self._workflow_scheduler.check_once(now)
            except Exception:  # noqa: BLE001 — un fallo de workflows no frena las automatizaciones
                log.exception("Error revisando los workflows programados")

    async def _notify_workflow_result(self, run: WorkflowRun) -> None:
        """El resultado de un workflow programado sale por el mismo
        `on_result` que las automatizaciones (notificación en la GUI, voz o
        consola), así no hace falta cablear un canal nuevo en cada modo."""
        if self.on_result is not None:
            aviso = Automation(name=f"Workflow {run.workflow}", trigger="", prompt="")
            await self.on_result(aviso, summarize(run))

    async def _run(self, automation: Automation, now: datetime) -> None:
        log.info("Ejecutando automatización '%s' (trigger: %s)", automation.name, automation.trigger)
        core = self._core_factory()
        momento = f"{_DIAS_ES[now.weekday()]} {now:%Y-%m-%d %H:%M}"
        entrada = f"[Automatización '{automation.name}' — {momento}]\n{automation.prompt}"

        try:
            resultado = await core.think(entrada)
        except Exception:  # noqa: BLE001 — una automatización rota no debe tumbar el engine
            log.exception("Error ejecutando la automatización '%s'", automation.name)
            resultado = "Ocurrió un error al ejecutar esta automatización."

        await asyncio.to_thread(
            save_automation,
            self._vault,
            Automation(
                name=automation.name,
                trigger=automation.trigger,
                prompt=automation.prompt,
                enabled=automation.enabled,
                last_run=now.isoformat(),
            ),
        )

        if self.on_result is not None:
            await self.on_result(automation, resultado)
