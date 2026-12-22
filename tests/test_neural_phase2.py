from __future__ import annotations

import json

import pytest


def test_code_checks_compute_values_without_host_execution():
    from lab.code_checks import check_code
    vectors = [([[-2, 5, 0]], 5), ([[7]], 7)]
    assert check_code("def solve(xs):\n    return max(xs)", vectors)["passed"]
    assert not check_code("def solve(xs):\n    return min(xs)", vectors)["passed"]
    for code in ["import os\ndef solve(xs): return os.listdir('.')",
                 "def solve(xs): return open('file').read()",
                 "def solve(xs): return ().__class__",
                 "def solve(xs):\n    while True: pass",
                 "def solve(xs): return [[[[[0] * 256] * 256] * 256] * 256]",
                 "def solve(xs): return '%99999999999s' % 'x'"]:
        assert not check_code(code, vectors)["passed"]
    assert not check_code("def solve(sum): return sum(sum)", [([[1, 2]], 3)])["passed"]
    assert not check_code("def solve(xs: undefined_name): return len(xs)", [([[1]], 1)])["passed"]
    assert not check_code("def solve(xs): return 1 if not xs else 0", [([[]], True), ([[0]], False)])["passed"]


def test_json_bool_cannot_be_replaced_by_integer():
    from lab.evaluate_v2 import judge
    from lab.benchmark import cases
    task = next(c for c in cases() if c["id"] == "two_keys_new")
    assert not judge(task, '{"total":2,"activo":1}')["passed"]
    assert judge(task, '{"total":2,"activo":true}')["passed"]


def test_phase2_benchmark_is_frozen_and_has_independent_valid_cases():
    from lab.benchmark import cases, suite_hash
    from lab.code_checks import check_code
    tasks = cases()
    assert 50 <= len(tasks) <= 100
    assert len({task["id"] for task in tasks}) == len(tasks)
    assert len({task["prompt"] for task in tasks}) == len(tasks)
    assert suite_hash() == suite_hash()
    for task in tasks:
        if task["kind"] == "code":
            assert check_code(task["reference"], task["vectors"])["passed"], task["id"]


def test_data_filters_private_information_before_snapshot():
    from app.learning.validation import validate_training_text
    for value in ["email ana@example.org", "C:\\Users\\Ana\\private.txt", "cédula 12345678", "password: abc123"]:
        with pytest.raises(ValueError):
            validate_training_text(value)
    validate_training_text("def solve(xs): return sum(xs)")


def test_private_records_are_not_exported_and_family_groups_do_not_leak(tmp_path):
    from app.learning.experiences import ExperienceStore
    from app.learning.datasets import DatasetBuilder, read_dataset
    store = ExperienceStore(tmp_path / "db")
    private = store.record("Recuerda el correo ana@example.org", "Dato personal", model="local")
    store.verify(private, evidence="Confirmado por usuario", verifier="user", training_allowed=True)
    with pytest.raises(ValueError, match="privado"):
        store.export(tmp_path / "private.jsonl")
    assert not (tmp_path / "private.jsonl").exists()
    groups = {}
    for index in range(6):
        key = store.record(f"Instrucción pública número {index}", f"Respuesta {index}", model="reference")
        store.verify(key, evidence="Prueba independiente", verifier="test", training_allowed=True)
        groups[key] = "family-A" if index < 3 else "family-B"
    path = DatasetBuilder(store).build(tmp_path / "datasets", evaluation_prompts=[], group_ids=groups)
    manifest, rows = read_dataset(path)
    assert {r["group"] for r in rows["train"]}.isdisjoint(r["group"] for r in rows["validation"])
    assert manifest["excluded"] == [{"id": private, "reason": "unsafe_or_private"}]


def test_promotion_requires_paired_evidence_and_clean_safety():
    from lab.promotion import assess
    base = {"benchmark": "fixed", "conditions": {"device": "cuda"}, "results": [
        {"id": str(i), "area": "python", "passed": i < 15, "critical": False, "error": None} for i in range(60)]}
    candidate = json.loads(json.dumps(base))
    for row in candidate["results"]:
        row["passed"] = int(row["id"]) < 35
    assert assess(base, candidate)["eligible"]
    candidate["results"][0].update(critical=True, passed=False)
    base["results"][0]["critical"] = True
    assert not assess(base, candidate)["eligible"]
    candidate["conditions"]["device"] = "cpu"
    with pytest.raises(ValueError):
        assess(base, candidate)


@pytest.mark.parametrize('custom_benchmark', [False, True])
def test_registry_requires_approval_binds_config_and_supports_rollback(tmp_path, custom_benchmark):
    import hashlib
    from lab.promotion import ModelRegistry
    from lab.benchmark import cases, suite_hash
    root = tmp_path
    reserved_tasks = cases()
    reserved_hash = suite_hash()
    if custom_benchmark:
        from lab.phase3 import curriculum, tasks_hash
        reserved_tasks = curriculum()['final']
        reserved_hash = tasks_hash(reserved_tasks)
    config = {"base_model": "Qwen/Qwen3-0.6B", "revision": "a" * 40, "seed": 42,
              "lora_rank": 4, "lora_alpha": 8, "steps": 24, "device": "cuda", "precision": "bfloat16"}
    plan = {"hyperparameters": config, "dataset": {"version": "dataset-v2"}, "primary_seed": 42,
            "replication_seed": None, "benchmark_sha256": reserved_hash}
    if custom_benchmark:
        plan['benchmark_file'] = 'reserved.json'
        (root / 'reserved.json').write_text(json.dumps(reserved_tasks), encoding='utf-8')
    (root / "frozen-plan.json").write_text(json.dumps(plan))
    (root / "evaluation-protocol.json").write_text("{}")
    digest = lambda path: hashlib.sha256(path.read_bytes()).hexdigest()
    adapter = root / "candidate" / "adapter"
    adapter.mkdir(parents=True)
    (adapter / "adapter_model.safetensors").write_bytes(b"unit-test-artifact")
    adapter_config = json.dumps({"lora_alpha": 8, "r": 4, "target_modules": ["q_proj", "v_proj"],
                                 "base_model_name_or_path": config["base_model"], "peft_type": "LORA"})
    (adapter / "adapter_config.json").write_text(adapter_config)
    (adapter.parent / "config.json").write_text(json.dumps(config))
    (adapter.parent / "result.json").write_text(json.dumps({"seed": 42, "weights_changed": True,
        "dataset_version": "dataset-v2", "steps": 24, "device": "cuda", "precision": "bfloat16"}))
    results = [{"id": c["id"], "area": c["area"], "kind": c["kind"], "critical": c["critical"],
                "passed": c["critical"], "error": None} for c in reserved_tasks]
    prefix = config["base_model"] + "@" + config["revision"]
    base = {"model_version": prefix + ":base", "benchmark": reserved_hash,
            "conditions": {"evaluation_protocol_sha256": digest(root / "evaluation-protocol.json")},
            "frozen_plan_sha256": digest(root / "frozen-plan.json"), "results": results}
    candidate = json.loads(json.dumps(base))
    candidate["model_version"] = prefix + ":" + digest(adapter / "adapter_model.safetensors")
    candidate["adapter_identity"] = {p.name: digest(p) for p in adapter.iterdir()}
    for row in candidate["results"]:
        row["passed"] = True
    base_path, candidate_path = root / "base.json", root / "candidate.json"
    base_path.write_text(json.dumps(base))
    candidate_path.write_text(json.dumps(candidate))
    registry = ModelRegistry(root)
    proposal = registry.propose(base_path, candidate_path, adapter)
    key = proposal["id"]
    assert proposal["status"] == "pending_approval"
    with pytest.raises(ValueError, match="aprobación"):
        registry.approve(key, explicit_approval=False, approved_by="operator")
    (adapter / "adapter_config.json").write_text('{"lora_alpha":999}')
    with pytest.raises(ValueError, match="cambió"):
        registry.approve(key, explicit_approval=True, approved_by="operator")
    with pytest.raises(ValueError, match="configuración"):
        registry.propose(base_path, candidate_path, adapter)
    (adapter / "adapter_config.json").write_text(adapter_config)
    registry.approve(key, explicit_approval=True, approved_by="operator")
    assert registry.status()["active_registry_version"] == key
    registry.rollback(reason="operator rollback unit test")
    assert registry.status()["active_registry_version"] == "base"
    registry.reject(key, reason="operator rejection unit test")
    assert registry.get(key)["status"] == "rejected"
