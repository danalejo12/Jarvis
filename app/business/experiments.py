"""Experimentos de negocio auditables, sin ejecutar acciones externas."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from enum import StrEnum
from math import isfinite
from pathlib import Path
from typing import Any
from uuid import uuid4

from app.business.models import utc_now
from app.database.db import connect, init_db


class ExperimentStatus(StrEnum):
    PLANNED = "planned"
    ACTIVE = "active"
    COMPLETED = "completed"
    STOPPED = "stopped"


@dataclass(frozen=True)
class BusinessExperiment:
    hypothesis: str
    expected_result: str
    actions: tuple[str, ...]
    opportunity_id: str | None = None
    investment_estimate: float = 0.0
    currency: str = "COP"
    status: ExperimentStatus = ExperimentStatus.PLANNED
    actual_result: str = ""
    declared_revenue: float = 0.0
    declared_cost: float = 0.0
    lessons: str = ""
    experiment_id: str = field(default_factory=lambda: uuid4().hex)
    created_at: str = field(default_factory=utc_now)
    updated_at: str = field(default_factory=utc_now)

    def __post_init__(self) -> None:
        if not self.hypothesis.strip() or not self.expected_result.strip():
            raise ValueError("El experimento requiere hipótesis y resultado esperado.")
        if not self.actions or not all(action.strip() for action in self.actions):
            raise ValueError("El experimento requiere al menos una acción concreta.")
        if len(self.currency.strip()) != 3:
            raise ValueError("La moneda debe usar un código ISO de tres letras.")
        for field_name in ("investment_estimate", "declared_revenue", "declared_cost"):
            value = getattr(self, field_name)
            if not isfinite(value) or value < 0:
                raise ValueError(f"{field_name} debe ser un número finito no negativo.")

    @property
    def declared_profit(self) -> float:
        return round(self.declared_revenue - self.declared_cost, 2)

    @property
    def roi_percent(self) -> float | None:
        return round((self.declared_profit / self.declared_cost) * 100, 2) if self.declared_cost else None

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.experiment_id, "hypothesis": self.hypothesis, "expected_result": self.expected_result,
            "actions": list(self.actions), "opportunity_id": self.opportunity_id,
            "investment_estimate": self.investment_estimate, "currency": self.currency.upper(),
            "status": self.status.value, "actual_result": self.actual_result,
            "declared_revenue": self.declared_revenue, "declared_cost": self.declared_cost,
            "declared_profit": self.declared_profit, "lessons": self.lessons,
            "created_at": self.created_at, "updated_at": self.updated_at,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "BusinessExperiment":
        return cls(
            experiment_id=str(raw["id"]), hypothesis=str(raw["hypothesis"]), expected_result=str(raw["expected_result"]),
            actions=tuple(str(item) for item in raw["actions"]), opportunity_id=raw.get("opportunity_id") or None,
            investment_estimate=float(raw.get("investment_estimate", 0)), currency=str(raw.get("currency", "COP")),
            status=ExperimentStatus(raw.get("status", ExperimentStatus.PLANNED)), actual_result=str(raw.get("actual_result") or ""),
            declared_revenue=float(raw.get("declared_revenue", 0)), declared_cost=float(raw.get("declared_cost", 0)),
            lessons=str(raw.get("lessons") or ""), created_at=str(raw.get("created_at") or utc_now()), updated_at=str(raw.get("updated_at") or utc_now()),
        )


class ExperimentStore:
    def __init__(self, database_path: Path) -> None:
        self._database_path = database_path
        init_db(database_path)

    def save(self, experiment: BusinessExperiment) -> BusinessExperiment:
        payload = json.dumps(experiment.to_dict(), ensure_ascii=False, sort_keys=True)
        with connect(self._database_path) as conn:
            conn.execute(
                """INSERT INTO business_experiments (experiment_id, opportunity_id, status, currency, experiment_data, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(experiment_id) DO UPDATE SET opportunity_id=excluded.opportunity_id, status=excluded.status,
                    currency=excluded.currency, experiment_data=excluded.experiment_data, updated_at=excluded.updated_at""",
                (experiment.experiment_id, experiment.opportunity_id, experiment.status.value, experiment.currency.upper(), payload, experiment.created_at, experiment.updated_at),
            )
            conn.commit()
        return experiment

    def get(self, experiment_id: str) -> BusinessExperiment | None:
        with connect(self._database_path) as conn:
            row = conn.execute("SELECT experiment_data FROM business_experiments WHERE experiment_id = ?", (experiment_id,)).fetchone()
        return BusinessExperiment.from_dict(json.loads(row["experiment_data"])) if row else None

    def list(
        self, *, status: ExperimentStatus | str | None = None, opportunity_id: str | None = None,
        limit: int = 50,
    ) -> list[BusinessExperiment]:
        params: list[object] = []
        query = "SELECT experiment_data FROM business_experiments"
        clauses: list[str] = []
        if status is not None:
            clauses.append("status = ?")
            params.append(ExperimentStatus(status).value)
        if opportunity_id is not None:
            clauses.append("opportunity_id = ?")
            params.append(opportunity_id)
        if clauses:
            query += " WHERE " + " AND ".join(clauses)
        query += " ORDER BY updated_at DESC LIMIT ?"
        params.append(max(1, min(int(limit), 200)))
        with connect(self._database_path) as conn:
            rows = conn.execute(query, params).fetchall()
        return [BusinessExperiment.from_dict(json.loads(row["experiment_data"])) for row in rows]

    def evaluate(self, experiment_id: str, *, actual_result: str, declared_revenue: float, declared_cost: float, lessons: str, status: ExperimentStatus = ExperimentStatus.COMPLETED) -> BusinessExperiment:
        existing = self.get(experiment_id)
        if existing is None:
            raise KeyError(f"No existe el experimento {experiment_id}.")
        if not actual_result.strip() or not lessons.strip():
            raise ValueError("La evaluación requiere resultado observado y lecciones.")
        updated = BusinessExperiment(**{**existing.__dict__, "actual_result": actual_result.strip(), "declared_revenue": declared_revenue, "declared_cost": declared_cost, "lessons": lessons.strip(), "status": status, "updated_at": utc_now()})
        return self.save(updated)
