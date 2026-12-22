from __future__ import annotations

import json
from pathlib import Path
from uuid import uuid4

from app.business.models import Evidence, Opportunity, OpportunityStatus, utc_now
from app.database.db import connect, init_db


class OpportunityStore:
    def __init__(self, database_path: Path) -> None:
        self._database_path = database_path
        init_db(database_path)

    def save(self, opportunity: Opportunity) -> None:
        with connect(self._database_path) as conn:
            conn.execute(
                """INSERT INTO business_opportunities
                (opportunity_id, title, problem, target_customer, evidence, estimates, score, confidence, status, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(opportunity_id) DO UPDATE SET evidence=excluded.evidence, estimates=excluded.estimates,
                score=excluded.score, confidence=excluded.confidence, status=excluded.status, updated_at=excluded.updated_at""",
                (opportunity.opportunity_id, opportunity.title, opportunity.problem, opportunity.target_customer,
                 json.dumps([e.to_dict() for e in opportunity.evidence]), json.dumps(opportunity.estimates),
                 opportunity.score, opportunity.confidence, opportunity.status.value, opportunity.created_at, opportunity.updated_at),
            )
            conn.commit()

    def get(self, opportunity_id: str) -> Opportunity | None:
        with connect(self._database_path) as conn:
            row = conn.execute("SELECT * FROM business_opportunities WHERE opportunity_id = ?", (opportunity_id,)).fetchone()
        return self._from_row(row) if row else None

    def list(self, *, status: str | None = None, limit: int = 20) -> list[Opportunity]:
        query, params = "SELECT * FROM business_opportunities", []
        if status:
            query += " WHERE status = ?"; params.append(status)
        query += " ORDER BY score DESC NULLS LAST, updated_at DESC LIMIT ?"; params.append(limit)
        with connect(self._database_path) as conn:
            rows = conn.execute(query, params).fetchall()
        return [self._from_row(row) for row in rows]

    def update_score(self, opportunity: Opportunity, *, score: float, confidence: float) -> Opportunity:
        updated = Opportunity(**{**opportunity.__dict__, "score": score, "confidence": confidence, "updated_at": utc_now()})
        self.save(updated)
        return updated

    def update_validation(self, opportunity: Opportunity, *, confidence: float, status: OpportunityStatus) -> Opportunity:
        updated = Opportunity(**{**opportunity.__dict__, "confidence": confidence, "status": status, "updated_at": utc_now()})
        self.save(updated)
        return updated

    def save_research_report(self, query: str, summary: str, sources: list[dict]) -> str:
        report_id = uuid4().hex
        with connect(self._database_path) as conn:
            conn.execute(
                "INSERT INTO business_research_reports (report_id, query, summary, sources, created_at) VALUES (?, ?, ?, ?, ?)",
                (report_id, query, summary, json.dumps(sources), utc_now()),
            )
            conn.commit()
        return report_id

    def get_research_report(self, report_id: str) -> dict | None:
        with connect(self._database_path) as conn:
            row = conn.execute(
                "SELECT * FROM business_research_reports WHERE report_id = ?", (report_id,),
            ).fetchone()
        return dict(row) if row is not None else None

    @staticmethod
    def _from_row(row) -> Opportunity:
        return Opportunity(
            opportunity_id=row["opportunity_id"], title=row["title"], problem=row["problem"], target_customer=row["target_customer"],
            evidence=tuple(Evidence.from_dict(item) for item in json.loads(row["evidence"])), estimates=json.loads(row["estimates"]),
            status=OpportunityStatus(row["status"]), score=row["score"], confidence=row["confidence"],
            created_at=row["created_at"], updated_at=row["updated_at"],
        )
