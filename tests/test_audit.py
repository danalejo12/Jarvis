from __future__ import annotations

from app.database.db import connect, init_db
from app.interfaces.tool import RiskLevel
from app.security.audit import AuditLogger


def test_record_writes_row_to_audit_log(tmp_path):
    db_path = tmp_path / "jarvis.db"
    init_db(db_path)
    logger = AuditLogger(db_path)

    logger.record(
        tool_name="escribir_archivo",
        risk_level=RiskLevel.MEDIUM,
        parameters={"ruta": "notas.txt", "contenido": "hola"},
        authorized=True,
        result="Se escribieron 4 caracteres.",
    )

    with connect(db_path) as conn:
        row = conn.execute("SELECT * FROM audit_log").fetchone()

    assert row["action"] == "tool_execution"
    assert row["tool_name"] == "escribir_archivo"
    assert row["risk_level"] == int(RiskLevel.MEDIUM)
    assert row["authorized"] == 1
    assert row["result"] == "Se escribieron 4 caracteres."
    assert '"ruta": "notas.txt"' in row["parameters"]


def test_record_stores_denied_attempts(tmp_path):
    db_path = tmp_path / "jarvis.db"
    init_db(db_path)
    logger = AuditLogger(db_path)

    logger.record(
        tool_name="ejecutar_comando",
        risk_level=RiskLevel.BLOCKED,
        parameters={"comando": "Remove-Item -Recurse C:\\"},
        authorized=False,
        result="El usuario no autorizó ejecutar esta herramienta.",
    )

    with connect(db_path) as conn:
        row = conn.execute("SELECT * FROM audit_log").fetchone()

    assert row["authorized"] == 0
    assert row["risk_level"] == int(RiskLevel.BLOCKED)
