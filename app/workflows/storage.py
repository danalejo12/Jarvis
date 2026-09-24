from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from app.core.logging_setup import get_logger
from app.database.db import connect, init_db
from app.workflows.models import WorkflowDefinition, WorkflowDefinitionError, parse_workflow

log = get_logger("workflows")


class WorkflowStore:
    """Definiciones de workflows en SQLite (tabla `workflow_definitions`,
    migración 5). Solo `crear_workflow` escribe acá: ver el comentario de la
    migración sobre por qué no se guardan como notas del vault.

    Se guarda el YAML original; al leer se vuelve a validar, así que un
    cambio de reglas en `parse_workflow` también aplica a los ya guardados.
    """

    def __init__(self, database_path: Path) -> None:
        self._database_path = database_path
        init_db(database_path)

    def save(self, workflow: WorkflowDefinition) -> None:
        with connect(self._database_path) as conn:
            conn.execute(
                """
                INSERT INTO workflow_definitions (name_key, name, source, updated_at) VALUES (?, ?, ?, ?)
                ON CONFLICT(name_key) DO UPDATE SET
                    name = excluded.name, source = excluded.source, updated_at = excluded.updated_at
                """,
                (
                    workflow.name.strip().lower(),
                    workflow.name,
                    workflow.source,
                    datetime.now(timezone.utc).isoformat(),
                ),
            )
            conn.commit()

    def list(self) -> list[WorkflowDefinition]:
        with connect(self._database_path) as conn:
            filas = conn.execute("SELECT name, source FROM workflow_definitions ORDER BY name").fetchall()
        workflows = []
        for fila in filas:
            try:
                workflows.append(parse_workflow(fila["source"]))
            except WorkflowDefinitionError as exc:
                log.warning("Workflow '%s' guardado ya no es válido — se ignora: %s", fila["name"], exc)
        return workflows

    def get(self, name: str) -> WorkflowDefinition | None:
        with connect(self._database_path) as conn:
            fila = conn.execute(
                "SELECT source FROM workflow_definitions WHERE name_key = ?", (name.strip().lower(),)
            ).fetchone()
        if fila is None:
            return None
        try:
            return parse_workflow(fila["source"])
        except WorkflowDefinitionError as exc:
            log.warning("Workflow '%s' guardado ya no es válido: %s", name, exc)
            return None
