from app.business.dashboard import business_snapshot
from app.business.finance import FinanceStore
from app.business.crm import CRMStore, Lead, LeadStage
from app.business.experiments import BusinessExperiment, ExperimentStatus, ExperimentStore


def test_business_snapshot_only_reports_persisted_manual_metrics(tmp_path):
    db = tmp_path / "jarvis.db"
    FinanceStore(db).record_income(500, "Ingreso declarado", currency="COP")
    CRMStore(db).save(Lead(organization="Cliente potencial", stage=LeadStage.WON))
    ExperimentStore(db).save(BusinessExperiment(
        hypothesis="x", expected_result="y", actions=("acción interna",), status=ExperimentStatus.ACTIVE,
    ))

    snapshot = business_snapshot(db)

    assert snapshot["declaredRevenue"] == 500
    assert snapshot["wonLeads"] == 1
    assert snapshot["conversionRate"] == 100
    assert snapshot["activeExperiments"] == 1
    assert snapshot["mrr"] is None
