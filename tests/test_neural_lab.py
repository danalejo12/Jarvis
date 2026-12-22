from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.learning.datasets import DatasetBuilder, read_dataset
from app.learning.evaluation import CASES, benchmark_hash, compare, evaluate
from app.learning.experiences import ExperienceStore
from app.interfaces.llm_provider import LLMResponse
from lab.seed import seed_dataset
from lab.train import load_config


def test_seed_and_partitions_are_disjoint_and_tamper_evident(tmp_path):
    path = seed_dataset(tmp_path / "seed.db", tmp_path / "datasets")
    manifest, rows = read_dataset(path)
    assert manifest["train"] == 10 and manifest["validation"] == 2
    assert {r["prompt"] for r in rows["train"]}.isdisjoint(r["prompt"] for r in rows["validation"])
    assert {r["prompt"] for r in rows["train"]}.isdisjoint(c.prompt for c in CASES)
    with (path / "train.jsonl").open("a") as handle:
        handle.write("{}\n")
    with pytest.raises(ValueError, match="modificado"):
        read_dataset(path)


def test_dataset_rejects_evaluation_leakage_and_conflicting_answers(tmp_path):
    store = ExperienceStore(tmp_path / "db")
    for prompt, response in [(CASES[0].prompt, "43"), ("otra pregunta", "otra respuesta"), ("tercera pregunta", "respuesta")]:
        key = store.record(prompt, response, model="reference")
        store.verify(key, evidence="Vector verificado independientemente", verifier="test", training_allowed=True)
    with pytest.raises(ValueError, match="Contaminación"):
        DatasetBuilder(store).build(tmp_path / "datasets", evaluation_prompts=[c.prompt for c in CASES])
    key = store.record("otra pregunta", "contradicción", model="reference")
    store.verify(key, evidence="Otra fuente", verifier="external", training_allowed=True)
    with pytest.raises(ValueError, match="contradictorias"):
        DatasetBuilder(store).build(tmp_path / "datasets", evaluation_prompts=[])


async def test_evaluation_comparison_detects_regressions(tmp_path):
    class Reference:
        async def generate(self, messages):
            return LLMResponse(next(c.expected for c in CASES if c.prompt == messages[0].content))
    before = await evaluate(Reference(), model_version="base", output=tmp_path / "base.json")
    assert before["passed"] == len(CASES)
    after = json.loads(json.dumps(before))
    after["model_version"] = "candidate"
    after["results"][0]["passed"] = False
    after["success_rate"] -= 1 / len(CASES)
    comparison = compare(before, after)
    assert comparison["regressions"] == [CASES[0].id]
    assert not comparison["recommend_promotion"]
    after["benchmark"] = "different"
    with pytest.raises(ValueError):
        compare(before, after)


def test_conservative_training_configuration(tmp_path):
    config = load_config(Path("lab/qwen3_lora.json"))
    assert config["microbatch"] == 1
    config["max_length"] = 16384
    path = tmp_path / "bad.json"
    path.write_text(json.dumps(config))
    with pytest.raises(ValueError, match="límites"):
        load_config(path)


def test_low_memory_stops_before_model_import(monkeypatch, tmp_path):
    from types import SimpleNamespace
    from lab.resources import resource_report
    monkeypatch.setattr("lab.resources.psutil.virtual_memory", lambda: SimpleNamespace(total=16 * 2**30, available=2**29))
    config = load_config(Path("lab/qwen3_lora.json"))
    report = resource_report(tmp_path, config)
    assert not report["permitted"] and "RAM disponible insuficiente" in report["reasons"]
