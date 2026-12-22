from __future__ import annotations

from dataclasses import dataclass

from app.business.models import Opportunity


@dataclass(frozen=True)
class OpportunityScore:
    score: float
    confidence: float
    rationale: str


def score_opportunity(opportunity: Opportunity) -> OpportunityScore:
    """Ranking reproducible. No infiere demanda: sin evidencia no puntúa."""
    if not opportunity.evidence:
        return OpportunityScore(0.0, 0.0, "Sin evidencia trazable: no se puede puntuar la oportunidad.")

    def metric(name: str, default: float = 50.0) -> float:
        value = float(opportunity.estimates.get(name, default))
        return max(0.0, min(100.0, value))

    demand = metric("demand")
    competition = metric("competition")
    complexity = metric("technical_complexity")
    automation = metric("automation_potential")
    risk = metric("risk")
    time_to_revenue = metric("time_to_revenue")
    evidence_quality = min(100.0, len(opportunity.evidence) * 25.0)
    score = round(
        demand * .30 + evidence_quality * .20 + (100 - competition) * .15
        + (100 - complexity) * .10 + automation * .10 + (100 - risk) * .10
        + (100 - time_to_revenue) * .05,
        1,
    )
    confidence = round(min(100.0, len(opportunity.evidence) * 20.0 + sum(bool(e.url) for e in opportunity.evidence) * 10.0), 1)
    return OpportunityScore(score, confidence, f"Puntuación basada en {len(opportunity.evidence)} evidencia(s) trazable(s); no confirma ventas ni demanda.")
