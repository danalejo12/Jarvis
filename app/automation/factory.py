from __future__ import annotations

from typing import Awaitable, Callable

from app.ai.jarvis_core import JarvisCore
from app.automation.engine import AutomationEngine
from app.automation.models import Automation
from app.core.config import Settings
from app.memory.vault import ObsidianVault
from app.workflows.scheduler import WorkflowScheduler


def build_automation_engine(
    settings: Settings,
    vault: ObsidianVault,
    core_factory: Callable[[], JarvisCore],
    on_result: Callable[[Automation, str], Awaitable[None]] | None = None,
    workflow_scheduler: WorkflowScheduler | None = None,
) -> AutomationEngine:
    return AutomationEngine(
        vault=vault,
        core_factory=core_factory,
        check_interval_seconds=settings.automation_check_interval_seconds,
        on_result=on_result,
        run_on_first_check=settings.automation_run_on_first_check,
        timezone=settings.timezone,
        workflow_scheduler=workflow_scheduler,
    )
