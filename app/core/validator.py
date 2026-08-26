"""Validación de afirmaciones contra evidencia real.

**Estado anterior (corregido en la Fase 1 de Second Brain):** este módulo no
importaba. Hacía `from app.core.evidence import EvidenceRecord, EvidenceType`
cuando `EvidenceType` nunca vivió ahí —vive en `app/evidence/models.py`— y
además leía campos (`evidence_type`, `content`, `metadata`) que el
`EvidenceRecord` de `app/core/evidence.py` no tiene. Cualquier `import` de
este archivo reventaba con `ImportError`; nadie lo importaba, así que la
suite nunca lo delató.

La corrección apunta al modelo formal de `app/evidence/models.py` (el
Pydantic, que sí tiene `type`, `data` y `metadata`) en vez de duplicar un
tercer modelo de evidencia. Los tipos `FILE_CONTENT`, `GIT_DIFF` y
`TEST_RUNNER` que este código ya asumía se agregaron a ese enum.

Regla que sostiene todo el módulo: **una afirmación sin evidencia devuelve
`False`.** Nunca "probablemente sí". El fallback a leer el disco o a correr
`git diff` en vivo existe solo para cuando no hay evidencia registrada del
hecho — y si tampoco eso se puede leer, la respuesta sigue siendo `False`.
"""

from __future__ import annotations

import os
import subprocess
from typing import Any

from app.evidence.models import EvidenceRecord, EvidenceType


class EvidenceValidator:
    """Valida claims contra los `EvidenceRecord` registrados."""

    def __init__(self, evidence_records: list[EvidenceRecord] | None = None) -> None:
        self.evidence_records: list[EvidenceRecord] = list(evidence_records or [])

    def add_evidence(self, record: EvidenceRecord) -> None:
        self.evidence_records.append(record)

    def records_of(self, evidence_type: EvidenceType) -> list[EvidenceRecord]:
        """Registros de un tipo, en orden de llegada. `EvidenceRecord` usa
        `use_enum_values`, así que `record.type` puede ser el enum o su
        string — se comparan ambos para no depender de ese detalle."""
        objetivo = getattr(evidence_type, "value", evidence_type)
        return [r for r in self.evidence_records if getattr(r.type, "value", r.type) == objetivo]

    def validate_file_content(self, path: str, expected_substrings: list[str]) -> bool:
        """El archivo existe y contiene TODOS los fragmentos esperados.

        Prioriza la evidencia registrada (lo que realmente se observó en el
        momento de la acción); solo si no hay ninguna cae a leer el disco."""
        registros = [r for r in self.records_of(EvidenceType.FILE_CONTENT) if r.source == path]

        if registros:
            contenido = str(registros[-1].data.get("content", ""))
        elif os.path.exists(path):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    contenido = f.read()
            except OSError:
                return False
        else:
            return False

        return all(sub in contenido for sub in expected_substrings)

    def validate_git_diff(self, expected_changes: list[str]) -> bool:
        """El diff contiene todos los cambios esperados."""
        registros = self.records_of(EvidenceType.GIT_DIFF)

        if registros:
            diff = str(registros[-1].data.get("content", ""))
        else:
            try:
                resultado = subprocess.run(
                    ["git", "diff"], capture_output=True, text=True, check=True
                )
                diff = resultado.stdout
            except (OSError, subprocess.SubprocessError):
                return False

        return all(cambio in diff for cambio in expected_changes)

    def validate_test_runner(self, min_passed: int = 1, require_zero_failed: bool = True) -> bool:
        """Los tests corrieron de verdad y pasaron.

        Sin evidencia de una corrida real devuelve `False`: es exactamente
        el caso que el sistema debe rechazar — declarar que los tests pasan
        sin haberlos ejecutado."""
        registros = self.records_of(EvidenceType.TEST_RUNNER)
        if not registros:
            return False

        datos: dict[str, Any] = {**registros[-1].data, **(registros[-1].metadata or {})}

        if not datos.get("success", False):
            return False
        if require_zero_failed and int(datos.get("failed", 0)) > 0:
            return False
        return int(datos.get("passed", 0)) >= min_passed
