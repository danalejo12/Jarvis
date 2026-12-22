"""CRM local y seguro para el Sales Engine.

Gestiona leads que el usuario decide guardar y sus siguientes acciones. No
descubre personas, no envía mensajes y no ejecuta contacto automático.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from uuid import uuid4

from app.business.models import utc_now
from app.database.db import connect, init_db


class LeadStage(StrEnum):
    """Estados explícitos del pipeline comercial."""

    NEW = "new"
    QUALIFIED = "qualified"
    DISCOVERY = "discovery"
    PROPOSAL = "proposal"
    NEGOTIATION = "negotiation"
    WON = "won"
    LOST = "lost"
    ON_HOLD = "on_hold"


_TERMINAL_STAGES = frozenset({LeadStage.WON, LeadStage.LOST})


@dataclass(frozen=True)
class LeadNote:
    content: str
    lead_id: str = ""
    note_id: str = field(default_factory=lambda: uuid4().hex)
    created_at: str = field(default_factory=utc_now)

    def __post_init__(self) -> None:
        if not self.content.strip():
            raise ValueError("La nota no puede estar vacía.")


@dataclass(frozen=True)
class Lead:
    organization: str
    contact_name: str = ""
    source: str = ""
    opportunity_id: str | None = None
    stage: LeadStage = LeadStage.NEW
    estimated_value: float | None = None
    next_action: str = ""
    next_action_at: str | None = None
    lead_id: str = field(default_factory=lambda: uuid4().hex)
    created_at: str = field(default_factory=utc_now)
    updated_at: str = field(default_factory=utc_now)
    notes: tuple[LeadNote, ...] = ()

    def __post_init__(self) -> None:
        if not self.organization.strip():
            raise ValueError("El lead requiere una organización o nombre.")
        if self.estimated_value is not None and self.estimated_value < 0:
            raise ValueError("El valor estimado no puede ser negativo.")
        if self.stage in _TERMINAL_STAGES and self.next_action.strip():
            raise ValueError("Un lead cerrado no puede conservar una próxima acción.")

    @property
    def is_closed(self) -> bool:
        return self.stage in _TERMINAL_STAGES


class CRMStore:
    """Persistencia SQLite de leads y notas, sin efectos externos."""

    def __init__(self, database_path: Path) -> None:
        self._database_path = database_path
        init_db(database_path)

    def save(self, lead: Lead) -> Lead:
        """Crea o actualiza un lead. Las notas se agregan con :meth:`add_note`."""
        with connect(self._database_path) as conn:
            conn.execute(
                """INSERT INTO business_leads
                (lead_id, organization, contact_name, source, opportunity_id, stage,
                 estimated_value, next_action, next_action_at, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(lead_id) DO UPDATE SET
                    organization=excluded.organization,
                    contact_name=excluded.contact_name,
                    source=excluded.source,
                    opportunity_id=excluded.opportunity_id,
                    stage=excluded.stage,
                    estimated_value=excluded.estimated_value,
                    next_action=excluded.next_action,
                    next_action_at=excluded.next_action_at,
                    updated_at=excluded.updated_at""",
                (
                    lead.lead_id, lead.organization.strip(), lead.contact_name.strip(),
                    lead.source.strip(), lead.opportunity_id, lead.stage.value,
                    lead.estimated_value, lead.next_action.strip(), lead.next_action_at,
                    lead.created_at, lead.updated_at,
                ),
            )
            conn.commit()
        return lead

    def get(self, lead_id: str) -> Lead | None:
        with connect(self._database_path) as conn:
            row = conn.execute("SELECT * FROM business_leads WHERE lead_id = ?", (lead_id,)).fetchone()
            notes = self._notes(conn, lead_id) if row else ()
        return self._from_row(row, notes) if row else None

    def list(
        self,
        *,
        stage: LeadStage | str | None = None,
        opportunity_id: str | None = None,
        limit: int = 50,
    ) -> list[Lead]:
        resolved_stage = LeadStage(stage).value if stage is not None else None
        clauses: list[str] = []
        params: list[object] = []
        if resolved_stage:
            clauses.append("stage = ?")
            params.append(resolved_stage)
        if opportunity_id is not None:
            clauses.append("opportunity_id = ?")
            params.append(opportunity_id)
        query = "SELECT * FROM business_leads"
        if clauses:
            query += " WHERE " + " AND ".join(clauses)
        query += " ORDER BY updated_at DESC, created_at DESC LIMIT ?"
        params.append(max(1, min(int(limit), 200)))
        with connect(self._database_path) as conn:
            rows = conn.execute(query, params).fetchall()
            notes_by_lead = {row["lead_id"]: self._notes(conn, row["lead_id"]) for row in rows}
        return [self._from_row(row, notes_by_lead[row["lead_id"]]) for row in rows]

    def move_stage(self, lead_id: str, stage: LeadStage | str) -> Lead:
        lead = self._require(lead_id)
        resolved_stage = LeadStage(stage)
        updated = Lead(
            **{
                **lead.__dict__,
                "stage": resolved_stage,
                "next_action": "" if resolved_stage in _TERMINAL_STAGES else lead.next_action,
                "next_action_at": None if resolved_stage in _TERMINAL_STAGES else lead.next_action_at,
                "updated_at": utc_now(),
            }
        )
        return self.save(updated)

    def set_next_action(self, lead_id: str, action: str, *, due_at: str | None = None) -> Lead:
        lead = self._require(lead_id)
        if lead.is_closed:
            raise ValueError("No se puede programar una acción para un lead cerrado.")
        if not action.strip():
            raise ValueError("La próxima acción no puede estar vacía.")
        updated = Lead(**{**lead.__dict__, "next_action": action.strip(), "next_action_at": due_at, "updated_at": utc_now()})
        return self.save(updated)

    def add_note(self, lead_id: str, content: str) -> LeadNote:
        note = LeadNote(lead_id=lead_id, content=content)
        self._require(lead_id)
        with connect(self._database_path) as conn:
            conn.execute(
                "INSERT INTO business_lead_notes (note_id, lead_id, content, created_at) VALUES (?, ?, ?, ?)",
                (note.note_id, note.lead_id, note.content.strip(), note.created_at),
            )
            conn.execute("UPDATE business_leads SET updated_at = ? WHERE lead_id = ?", (utc_now(), lead_id))
            conn.commit()
        return note

    def _require(self, lead_id: str) -> Lead:
        lead = self.get(lead_id)
        if lead is None:
            raise KeyError(f"No existe el lead {lead_id}.")
        return lead

    @staticmethod
    def _notes(conn, lead_id: str) -> tuple[LeadNote, ...]:
        rows = conn.execute(
            "SELECT note_id, lead_id, content, created_at FROM business_lead_notes WHERE lead_id = ? ORDER BY created_at ASC",
            (lead_id,),
        ).fetchall()
        return tuple(LeadNote(note_id=row["note_id"], lead_id=row["lead_id"], content=row["content"], created_at=row["created_at"]) for row in rows)

    @staticmethod
    def _from_row(row, notes: tuple[LeadNote, ...]) -> Lead:
        return Lead(
            lead_id=row["lead_id"], organization=row["organization"], contact_name=row["contact_name"],
            source=row["source"], opportunity_id=row["opportunity_id"], stage=LeadStage(row["stage"]),
            estimated_value=row["estimated_value"], next_action=row["next_action"],
            next_action_at=row["next_action_at"], created_at=row["created_at"], updated_at=row["updated_at"], notes=notes,
        )
