"""Métricas conservadoras para el panel del Income Engine."""

from __future__ import annotations

from pathlib import Path

from app.business.crm import CRMStore, LeadStage
from app.business.experiments import ExperimentStatus, ExperimentStore
from app.business.finance import FinanceStore
from app.business.planner import BusinessPlanStore, PlanStatus
from app.business.store import OpportunityStore


def business_snapshot(database_path: Path, *, currency: str = "COP") -> dict[str, object]:
    """Devuelve solamente conteos y sumas que existen en la base local.

    Las magnitudes financieras se llaman ``declared_*`` para no implicar una
    conciliación bancaria. MRR queda ``None`` hasta que se implemente una
    fuente explícita de ingresos recurrentes.
    """
    finance = FinanceStore(database_path).summary(currency=currency)
    leads = CRMStore(database_path).list(limit=200)
    opportunities = OpportunityStore(database_path).list(limit=200)
    experiments = ExperimentStore(database_path).list(limit=200)
    plans = BusinessPlanStore(database_path)
    plan_count = sum(len(plans.list_for_opportunity(item.opportunity_id)) for item in opportunities)
    won = sum(lead.stage is LeadStage.WON for lead in leads)
    closed = sum(lead.stage in {LeadStage.WON, LeadStage.LOST} for lead in leads)
    return {
        "currency": finance.currency,
        "declaredRevenue": finance.revenue,
        "declaredExpenses": finance.expenses,
        "declaredNetProfit": finance.net_profit,
        "roiPercent": finance.roi_percent,
        "mrr": None,
        "leads": len(leads),
        "wonLeads": won,
        "conversionRate": round(won / closed * 100, 2) if closed else None,
        "opportunities": len(opportunities),
        "validatedOpportunities": sum(item.status.value == "validated" for item in opportunities),
        "businessPlans": plan_count,
        "activeExperiments": sum(item.status is ExperimentStatus.ACTIVE for item in experiments),
        "totalExperiments": len(experiments),
        "disclaimer": "Las cifras financieras proceden solo de registros manuales; MRR y conversión pueden no estar disponibles.",
    }
