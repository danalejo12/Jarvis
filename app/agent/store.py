from __future__ import annotations

import json
from pathlib import Path

from app.agent.task import Task


class TaskStore:
    """Persistencia básica de tareas: un archivo JSON por `task_id` (mismo
    patrón que `ui_state.json`, Fase 12 Definitiva — sin ceremonia de
    esquema para una base que todavía va a cambiar). Interfaz angosta a
    propósito: migrar a SQLite después no debería requerir tocar
    `AgentRuntime`."""

    def __init__(self, base_dir: Path) -> None:
        self._base_dir = base_dir

    def _path_for(self, task_id: str) -> Path:
        return self._base_dir / f"{task_id}.json"

    def save(self, task: Task) -> None:
        self._base_dir.mkdir(parents=True, exist_ok=True)
        self._path_for(task.task_id).write_text(
            json.dumps(task.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8"
        )

    def load(self, task_id: str) -> Task | None:
        ruta = self._path_for(task_id)
        if not ruta.exists():
            return None
        return Task.from_dict(json.loads(ruta.read_text(encoding="utf-8")))

    def list_ids(self) -> list[str]:
        if not self._base_dir.exists():
            return []
        return sorted(p.stem for p in self._base_dir.glob("*.json"))
