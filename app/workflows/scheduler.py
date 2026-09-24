from __future__ import annotations

import asyncio
from datetime import datetime
from typing import Awaitable, Callable
from zoneinfo import ZoneInfo

from app.automation.triggers import is_due
from app.core.logging_setup import get_logger
from app.memory.vault import ObsidianVault
from app.workflows.history import WorkflowHistory, WorkflowRun
from app.workflows.runner import WorkflowRunner
from app.workflows.storage import list_workflows

log = get_logger("workflows")


class WorkflowScheduler:
    """Dispara los workflows con `trigger:` cuando les toca. Reutiliza
    `is_due` de las automatizaciones (mismo formato de trigger, misma
    semántica de `run_on_first_check`), así que un workflow se programa
    exactamente igual que una automatización.

    `last_run` sale del historial (última ejecución `programado`), no de un
    campo en la nota: una ejecución manual no corre el reloj del trigger, y
    no hay que reescribir el YAML del usuario en cada ejecución.

    El `runner` que recibe debe usar `AutoDenyConfirmationProvider` (ver
    `main.py`): en una ejecución programada no hay nadie para aprobar.
    """

    def __init__(
        self,
        vault: ObsidianVault,
        runner: WorkflowRunner,
        history: WorkflowHistory,
        *,
        timezone: str = "UTC",
        run_on_first_check: bool = True,
        on_result: Callable[[WorkflowRun], Awaitable[None]] | None = None,
    ) -> None:
        self._vault = vault
        self._runner = runner
        self._history = history
        self._timezone = ZoneInfo(timezone)
        self._run_on_first_check = run_on_first_check
        self.on_result = on_result

    async def check_once(self, now: datetime | None = None) -> None:
        now = now or datetime.now(self._timezone)
        for workflow in await asyncio.to_thread(list_workflows, self._vault):
            if not workflow.enabled or workflow.trigger is None:
                continue
            last_run = await asyncio.to_thread(self._history.last_scheduled_start, workflow.name)
            if last_run is not None and now.tzinfo is not None and last_run.tzinfo is None:
                last_run = last_run.replace(tzinfo=self._timezone)
            if not is_due(workflow.trigger, last_run, now, run_on_first_check=self._run_on_first_check):
                continue
            log.info("Ejecutando workflow programado '%s' (%s)", workflow.name, workflow.trigger)
            try:
                run = await self._runner.run(workflow, trigger="programado", now=now)
            except Exception:  # noqa: BLE001 — un workflow roto no debe tumbar el scheduler
                log.exception("Error ejecutando el workflow '%s'", workflow.name)
                continue
            if self.on_result is not None:
                await self.on_result(run)
