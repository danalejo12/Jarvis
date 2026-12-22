from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.database.db import connect
from app.interfaces.tool import RiskLevel
from app.security.redaction import redact_sensitive


class AuditLogger:
    """Registra en la tabla `audit_log` cada intento de ejecución de una
    tool: qué se pidió, con qué nivel de riesgo, si se autorizó, y el
    resultado. Nunca registra secretos (API keys, tokens) — solo los
    parámetros que el propio usuario le pidió a JARVIS ejecutar."""

    def __init__(self, database_path: Path) -> None:
        self._database_path = database_path

    def record(
        self,
        *,
        tool_name: str,
        risk_level: RiskLevel,
        parameters: dict[str, Any],
        authorized: bool,
        result: str,
    ) -> None:
        with connect(self._database_path) as conn:
            conn.execute(
                "INSERT INTO audit_log "
                "(timestamp, action, tool_name, risk_level, parameters, result, authorized) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    datetime.now(timezone.utc).isoformat(),
                    "tool_execution",
                    tool_name,
                    int(risk_level),
                    json.dumps(redact_sensitive(parameters), ensure_ascii=False, default=str),
                    str(redact_sensitive(result)),
                    int(authorized),
                ),
            )
            conn.commit()
