from __future__ import annotations

from app.database.db import connect, init_db


def test_init_db_creates_file_and_schema(tmp_path):
    db_path = tmp_path / "sub" / "jarvis.db"
    init_db(db_path)

    assert db_path.exists()

    with connect(db_path) as conn:
        tables = {
            row["name"]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }

    assert "audit_log" in tables
    assert "conversations" in tables


def test_init_db_is_idempotent_and_preserves_data(tmp_path):
    db_path = tmp_path / "jarvis.db"
    init_db(db_path)

    with connect(db_path) as conn:
        conn.execute(
            "INSERT INTO conversations (timestamp, role, content) VALUES (?, ?, ?)",
            ("2026-08-15T00:00:00", "user", "hola"),
        )
        conn.commit()

    init_db(db_path)  # no debe fallar ni borrar datos existentes

    with connect(db_path) as conn:
        row = conn.execute("SELECT COUNT(*) AS c FROM conversations").fetchone()

    assert row["c"] == 1
