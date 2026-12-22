from __future__ import annotations

import pytest

from app.business.finance import EntryType, FinanceStore, FinancialEntry


def test_registra_entradas_manuales_y_las_persiste(tmp_path):
    store = FinanceStore(tmp_path / "jarvis.db")

    income = store.record_income(1_200_000, "Factura declarada por usuario", category="sales")
    expense = store.record_expense(300_000, "Anuncios declarados por usuario", category="marketing")

    entries = store.list_entries()
    assert {entry.entry_id for entry in entries} == {income.entry_id, expense.entry_id}
    assert all(entry.provenance == "manual" for entry in entries)


def test_resumen_calcula_utilidades_y_roi_desde_registros_manuales(tmp_path):
    store = FinanceStore(tmp_path / "jarvis.db")
    store.record_income(1_000, "Ingreso declarado", category="sales")
    store.record_expense(250, "Costo directo declarado", category="direct_cost")
    store.record_expense(150, "Operación declarada", category="operating")

    summary = store.summary()

    assert summary.revenue == 1_000
    assert summary.expenses == 400
    assert summary.direct_costs == 250
    assert summary.gross_profit == 750
    assert summary.net_profit == 600
    assert summary.roi_percent == 150.0
    assert summary.entry_count == 3
    assert "únicamente en registros manuales" in summary.disclaimer


def test_no_hay_roi_si_no_hay_inversion_registrada(tmp_path):
    store = FinanceStore(tmp_path / "jarvis.db")
    store.record_income(500, "Ingreso declarado", category="sales")

    summary = store.summary()

    assert summary.expenses == 0
    assert summary.roi_percent is None


def test_resumen_separa_moneda_y_oportunidad(tmp_path):
    store = FinanceStore(tmp_path / "jarvis.db")
    store.record_income(100, "Oportunidad A", opportunity_id="a")
    store.record_income(900, "Oportunidad B", opportunity_id="b")
    store.record_income(50, "USD", currency="USD", opportunity_id="a")

    assert store.summary(opportunity_id="a").revenue == 100
    assert store.summary(currency="USD", opportunity_id="a").revenue == 50


@pytest.mark.parametrize(
    "kwargs",
    [
        {"amount": 0, "description": "Sin monto"},
        {"amount": float("inf"), "description": "No finito"},
        {"amount": 1, "description": "   "},
        {"amount": 1, "description": "Dato", "provenance": "bank"},
    ],
)
def test_rechaza_datos_que_podrian_falsear_el_libro(kwargs):
    with pytest.raises(ValueError):
        FinancialEntry(EntryType.INCOME, **kwargs)
