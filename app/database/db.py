from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from app.database.migrations import LATEST_VERSION, apply_migrations, current_version


@contextmanager
def connect(database_path: Path) -> Iterator[sqlite3.Connection]:
    conn = sqlite3.connect(database_path)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()


def init_db(database_path: Path) -> None:
    """Crea/actualiza el esquema. Idempotente.

    Second Brain (Fase 1): el esquema pasó de un `CREATE TABLE IF NOT EXISTS`
    suelto a migraciones versionadas (`app/database/migrations.py`). El
    comportamiento observable no cambia para una base existente — la
    migración 1 es exactamente el esquema anterior, con `IF NOT EXISTS`, así
    que adoptar una base vieja no toca ni una fila; solo se agrega la tabla
    `schema_version` y las tablas del grafo de conocimiento.
    """
    database_path.parent.mkdir(parents=True, exist_ok=True)
    with connect(database_path) as conn:
        apply_migrations(conn)


def schema_version(database_path: Path) -> int:
    """Versión de esquema de una base existente — útil para diagnóstico
    (`--providers` y el panel de estado) y para los tests de migración."""
    with connect(database_path) as conn:
        return current_version(conn)


def latest_schema_version() -> int:
    return LATEST_VERSION
