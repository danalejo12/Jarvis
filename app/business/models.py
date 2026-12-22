from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import StrEnum
from typing import Any
from uuid import uuid4


class OpportunityStatus(StrEnum):
    CANDIDATE = "candidate"
    RESEARCHING = "researching"
    VALIDATED = "validated"
    REJECTED = "rejected"
    PLANNED = "planned"


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass(frozen=True)
class Evidence:
    """Una observación trazable, no una afirmación del modelo."""

    source: str
    summary: str
    url: str = ""
    observed_at: str = field(default_factory=utc_now)

    def __post_init__(self) -> None:
        if not self.source.strip() or not self.summary.strip():
            raise ValueError("Cada evidencia requiere fuente y resumen.")

    def to_dict(self) -> dict[str, str]:
        return {"source": self.source, "summary": self.summary, "url": self.url, "observed_at": self.observed_at}

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "Evidence":
        return cls(
            # Las tools se muestran en español, por lo que un modelo suele
            # devolver fuente/resumen. Aceptar ambos vocabularios evita
            # descartar evidencia válida por un detalle de serialización.
            source=str(raw.get("source") or raw.get("fuente") or "").strip(),
            summary=str(raw.get("summary") or raw.get("resumen") or "").strip(),
            url=str(raw.get("url") or raw.get("enlace") or raw.get("URL") or "").strip(),
            observed_at=str(raw.get("observed_at") or raw.get("observado_en") or utc_now()),
        )


@dataclass(frozen=True)
class Opportunity:
    title: str
    problem: str
    target_customer: str
    evidence: tuple[Evidence, ...]
    estimates: dict[str, float] = field(default_factory=dict)
    status: OpportunityStatus = OpportunityStatus.CANDIDATE
    score: float | None = None
    confidence: float = 0.0
    opportunity_id: str = field(default_factory=lambda: uuid4().hex)
    created_at: str = field(default_factory=utc_now)
    updated_at: str = field(default_factory=utc_now)

    def __post_init__(self) -> None:
        if not self.title.strip() or not self.problem.strip() or not self.target_customer.strip():
            raise ValueError("La oportunidad requiere título, problema y cliente objetivo.")

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.opportunity_id, "title": self.title, "problem": self.problem,
            "target_customer": self.target_customer, "evidence": [e.to_dict() for e in self.evidence],
            "estimates": self.estimates, "status": self.status.value, "score": self.score,
            "confidence": self.confidence, "created_at": self.created_at, "updated_at": self.updated_at,
        }
