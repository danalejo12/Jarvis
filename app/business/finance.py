"""Libro financiero manual y cálculos transparentes para el Income Engine.

Este módulo no se conecta a bancos, pasarelas ni facturación. Cada fila es una
anotación explícita del usuario (``provenance='manual'``), por lo que los
resúmenes sólo describen lo que fue registrado en JARVIS y nunca una
transacción que el sistema haya supuesto u observado indirectamente.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import StrEnum
from math import isfinite
from pathlib import Path
from uuid import uuid4

from app.database.db import connect, init_db


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class EntryType(StrEnum):
    INCOME = "income"
    EXPENSE = "expense"


@dataclass(frozen=True)
class FinancialEntry:
    """Un ingreso o gasto declarado manualmente por la persona usuaria."""

    entry_type: EntryType
    amount: float
    description: str
    category: str = "operating"
    currency: str = "COP"
    opportunity_id: str | None = None
    occurred_at: str = field(default_factory=utc_now)
    provenance: str = "manual"
    entry_id: str = field(default_factory=lambda: uuid4().hex)
    recorded_at: str = field(default_factory=utc_now)

    def __post_init__(self) -> None:
        if not isfinite(self.amount) or self.amount <= 0:
            raise ValueError("El monto debe ser un número finito mayor que cero.")
        if not self.description.strip():
            raise ValueError("Cada registro financiero requiere una descripción.")
        if not self.category.strip():
            raise ValueError("Cada registro financiero requiere una categoría.")
        if len(self.currency.strip()) != 3:
            raise ValueError("La moneda debe usar un código ISO de tres letras.")
        if self.provenance != "manual":
            raise ValueError("Los registros financieros sólo se aceptan con procedencia manual.")


@dataclass(frozen=True)
class FinancialSummary:
    """Totales calculados exclusivamente desde entradas manuales almacenadas."""

    currency: str
    revenue: float
    expenses: float
    direct_costs: float
    gross_profit: float
    net_profit: float
    roi_percent: float | None
    entry_count: int

    @property
    def disclaimer(self) -> str:
        return (
            "Cálculo basado únicamente en registros manuales guardados; "
            "no confirma pagos, cobros ni saldos bancarios."
        )


class FinanceStore:
    """Persistencia SQLite de un libro financiero manual, por moneda."""

    def __init__(self, database_path: Path) -> None:
        self._database_path = database_path
        init_db(database_path)

    def record(self, entry: FinancialEntry) -> FinancialEntry:
        with connect(self._database_path) as conn:
            conn.execute(
                """INSERT INTO business_finance_entries
                (entry_id, entry_type, amount, currency, category, description,
                 opportunity_id, occurred_at, provenance, recorded_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    entry.entry_id,
                    entry.entry_type.value,
                    entry.amount,
                    entry.currency.upper(),
                    entry.category.strip(),
                    entry.description.strip(),
                    entry.opportunity_id,
                    entry.occurred_at,
                    entry.provenance,
                    entry.recorded_at,
                ),
            )
            conn.commit()
        return entry

    def record_income(self, amount: float, description: str, **kwargs: object) -> FinancialEntry:
        return self.record(FinancialEntry(EntryType.INCOME, amount, description, **kwargs))

    def record_expense(self, amount: float, description: str, **kwargs: object) -> FinancialEntry:
        return self.record(FinancialEntry(EntryType.EXPENSE, amount, description, **kwargs))

    def list_entries(
        self,
        *,
        opportunity_id: str | None = None,
        currency: str | None = None,
        limit: int = 100,
    ) -> list[FinancialEntry]:
        query = "SELECT * FROM business_finance_entries"
        clauses: list[str] = []
        params: list[object] = []
        if opportunity_id is not None:
            clauses.append("opportunity_id = ?")
            params.append(opportunity_id)
        if currency is not None:
            clauses.append("currency = ?")
            params.append(currency.upper())
        if clauses:
            query += " WHERE " + " AND ".join(clauses)
        query += " ORDER BY occurred_at DESC, recorded_at DESC LIMIT ?"
        params.append(max(1, min(limit, 1_000)))
        with connect(self._database_path) as conn:
            rows = conn.execute(query, params).fetchall()
        return [self._entry_from_row(row) for row in rows]

    def summary(
        self,
        *,
        currency: str = "COP",
        opportunity_id: str | None = None,
    ) -> FinancialSummary:
        entries = self.list_entries(opportunity_id=opportunity_id, currency=currency, limit=1_000)
        revenue = sum(entry.amount for entry in entries if entry.entry_type is EntryType.INCOME)
        expenses = sum(entry.amount for entry in entries if entry.entry_type is EntryType.EXPENSE)
        direct_costs = sum(
            entry.amount
            for entry in entries
            if entry.entry_type is EntryType.EXPENSE and entry.category.casefold() == "direct_cost"
        )
        gross_profit = revenue - direct_costs
        net_profit = revenue - expenses
        roi_percent = round((net_profit / expenses) * 100, 2) if expenses else None
        return FinancialSummary(
            currency=currency.upper(),
            revenue=round(revenue, 2),
            expenses=round(expenses, 2),
            direct_costs=round(direct_costs, 2),
            gross_profit=round(gross_profit, 2),
            net_profit=round(net_profit, 2),
            roi_percent=roi_percent,
            entry_count=len(entries),
        )

    @staticmethod
    def _entry_from_row(row: object) -> FinancialEntry:
        return FinancialEntry(
            entry_id=row["entry_id"],  # type: ignore[index]
            entry_type=EntryType(row["entry_type"]),  # type: ignore[index]
            amount=float(row["amount"]),  # type: ignore[index]
            currency=row["currency"],  # type: ignore[index]
            category=row["category"],  # type: ignore[index]
            description=row["description"],  # type: ignore[index]
            opportunity_id=row["opportunity_id"],  # type: ignore[index]
            occurred_at=row["occurred_at"],  # type: ignore[index]
            provenance=row["provenance"],  # type: ignore[index]
            recorded_at=row["recorded_at"],  # type: ignore[index]
        )
