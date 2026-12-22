from app.business.experiments import BusinessExperiment, ExperimentStatus, ExperimentStore


def test_experiment_store_records_declared_results_and_learnings(tmp_path):
    store = ExperimentStore(tmp_path / "jarvis.db")
    experiment = store.save(BusinessExperiment(
        hypothesis="Una demo mejora la conversión", expected_result="Dos respuestas", actions=("Preparar borrador",),
        investment_estimate=100, currency="COP",
    ))

    evaluated = store.evaluate(
        experiment.experiment_id, actual_result="Una respuesta", declared_revenue=500,
        declared_cost=100, lessons="Mejorar la segmentación", status=ExperimentStatus.COMPLETED,
    )

    assert evaluated.declared_profit == 400
    assert evaluated.roi_percent == 400
    assert store.list(status="completed")[0].lessons == "Mejorar la segmentación"


def test_experiment_rejects_missing_hypothesis_or_actions():
    import pytest

    with pytest.raises(ValueError):
        BusinessExperiment(hypothesis="", expected_result="x", actions=("x",))
    with pytest.raises(ValueError):
        BusinessExperiment(hypothesis="x", expected_result="x", actions=())


def test_experiment_store_can_filter_by_opportunity(tmp_path):
    store = ExperimentStore(tmp_path / "jarvis.db")
    store.save(BusinessExperiment(hypothesis="a", expected_result="x", actions=("x",), opportunity_id="one"))
    store.save(BusinessExperiment(hypothesis="b", expected_result="x", actions=("x",), opportunity_id="two"))

    assert [item.hypothesis for item in store.list(opportunity_id="one")] == ["a"]
