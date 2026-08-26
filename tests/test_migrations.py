from __future__ import annotations

import sqlite3

from app.database.db import connect, init_db, latest_schema_version, schema_version
from app.database.migrations import LATEST_VERSION, MIGRATIONS, apply_migrations, current_version


def _tables(db_path) -> set[str]:
    with connect(db_path) as conn:
        return {
            row["name"]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }


def test_las_versiones_son_consecutivas_y_unicas():
    versiones = [m.version for m in MIGRATIONS]
    assert versiones == sorted(versiones)
    assert len(set(versiones)) == len(versiones)
    assert versiones == list(range(1, len(versiones) + 1))


def test_ninguna_migracion_borra_datos():
    """Una migración que puede perder datos del usuario no se ejecuta sola."""
    for migration in MIGRATIONS:
        sql = migration.sql.upper()
        assert "DROP TABLE" not in sql, migration.name
        assert "DELETE FROM" not in sql, migration.name
        assert "DROP COLUMN" not in sql, migration.name


def test_init_db_deja_la_base_en_la_ultima_version(tmp_path):
    db = tmp_path / "jarvis.db"
    init_db(db)
    assert schema_version(db) == LATEST_VERSION == latest_schema_version()


def test_init_db_crea_las_tablas_del_grafo(tmp_path):
    db = tmp_path / "jarvis.db"
    init_db(db)
    tablas = _tables(db)
    assert {"audit_log", "conversations", "knowledge_nodes", "knowledge_relations"} <= tablas


def test_aplicar_dos_veces_es_no_op(tmp_path):
    db = tmp_path / "jarvis.db"
    init_db(db)
    with connect(db) as conn:
        aplicadas = apply_migrations(conn)
    assert aplicadas == []


def test_adopta_una_base_preexistente_sin_perder_filas(tmp_path):
    """Simula una base creada por la versión de JARVIS anterior a las
    migraciones: tablas viejas, sin `schema_version`, con datos reales."""
    db = tmp_path / "vieja.db"
    conn = sqlite3.connect(db)
    conn.executescript(
        """
        CREATE TABLE conversations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp TEXT NOT NULL, role TEXT NOT NULL, content TEXT NOT NULL
        );
        CREATE TABLE audit_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT, timestamp TEXT NOT NULL,
            action TEXT NOT NULL, tool_name TEXT, risk_level INTEGER NOT NULL,
            parameters TEXT, result TEXT, authorized INTEGER NOT NULL
        );
        """
    )
    conn.execute(
        "INSERT INTO conversations (timestamp, role, content) VALUES (?, ?, ?)",
        ("2026-01-01T00:00:00", "user", "hola"),
    )
    conn.commit()
    conn.close()

    init_db(db)

    assert schema_version(db) == LATEST_VERSION
    with connect(db) as c:
        assert c.execute("SELECT COUNT(*) AS n FROM conversations").fetchone()["n"] == 1
    assert "knowledge_nodes" in _tables(db)


def test_current_version_es_cero_en_una_base_nueva(tmp_path):
    db = tmp_path / "nueva.db"
    with connect(db) as conn:
        assert current_version(conn) == 0
