from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from app.database.db import connect, init_db


@dataclass
class StepRecord:
    id: str
    status: str  # ok | failed | skipped | rejected
    output: str = ""
    error: str | None = None
    attempts: int = 0
    duration_seconds: float = 0.0


@dataclass
class WorkflowRun:
    run_id: str
    workflow: str
    trigger: str  # manual | programado
    status: str  # running | success | failed | rejected
    started_at: str
    finished_at: str | None = None
    inputs: dict[str, Any] = field(default_factory=dict)
    steps: list[StepRecord] = field(default_factory=list)
    error: str | None = None


class WorkflowHistory:
    """Historial de ejecuciones en SQLite (tabla `workflow_runs`, migración
    4). Se guarda al empezar y al terminar cada ejecución: si JARVIS se
    cierra a mitad, queda registrada como `running` en vez de desaparecer."""

    def __init__(self, database_path: Path) -> None:
        self._database_path = database_path
        init_db(database_path)

    def save(self, run: WorkflowRun) -> None:
        with connect(self._database_path) as conn:
            conn.execute(
                """
                INSERT INTO workflow_runs (run_id, workflow, trigger, status, started_at, finished_at, inputs, steps, error)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(run_id) DO UPDATE SET
                    status = excluded.status, finished_at = excluded.finished_at,
                    steps = excluded.steps, error = excluded.error
                """,
                (
                    run.run_id, run.workflow, run.trigger, run.status, run.started_at, run.finished_at,
                    json.dumps(run.inputs, ensure_ascii=False, default=str),
                    json.dumps([asdict(s) for s in run.steps], ensure_ascii=False),
                    run.error,
                ),
            )
            conn.commit()

    def recent(self, workflow: str | None = None, limit: int = 10) -> list[WorkflowRun]:
        sql = "SELECT * FROM workflow_runs"
        params: tuple[Any, ...] = ()
        if workflow:
            sql += " WHERE lower(workflow) = lower(?)"
            params = (workflow,)
        sql += " ORDER BY started_at DESC LIMIT ?"
        with connect(self._database_path) as conn:
            filas = conn.execute(sql, (*params, limit)).fetchall()
        return [_from_row(f) for f in filas]

    def last_scheduled_start(self, workflow: str) -> datetime | None:
        with connect(self._database_path) as conn:
            fila = conn.execute(
                "SELECT max(started_at) FROM workflow_runs WHERE workflow = ? AND trigger = 'programado'",
                (workflow,),
            ).fetchone()
        return datetime.fromisoformat(fila[0]) if fila and fila[0] else None


def _from_row(fila: Any) -> WorkflowRun:
    return WorkflowRun(
        run_id=fila["run_id"],
        workflow=fila["workflow"],
        trigger=fila["trigger"],
        status=fila["status"],
        started_at=fila["started_at"],
        finished_at=fila["finished_at"],
        inputs=json.loads(fila["inputs"]),
        steps=[StepRecord(**s) for s in json.loads(fila["steps"])],
        error=fila["error"],
    )
