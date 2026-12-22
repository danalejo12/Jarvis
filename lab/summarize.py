"""Summarize immutable phase-2 artifacts; never train or select a new candidate."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from lab.promotion import ModelRegistry, assess


def summarize(root: Path) -> dict:
    def read(relative: str) -> dict:
        return json.loads((root / relative).read_text(encoding="utf-8"))
    reports = {"base": read("base-evaluation.json"), "primary_seed_42": read("candidate-42-evaluation.json"),
               "replication_seed_43": read("candidate-43-evaluation.json"),
               "previous_cpu_adapter": read("previous-candidate-evaluation.json")}
    models = {}
    for name, report in reports.items():
        code = [r for r in report["results"] if r["kind"] == "code"]
        tokens = sum(r["generation"].get("completion_tokens", 0) for r in report["results"])
        models[name] = {"passed": report["passed"], "tests": report["tests"], "areas": report["areas"],
                        "code_functions_passed": sum(r["passed"] for r in code), "code_functions": len(code),
                        "code_vector_tests_passed": sum(r["judge"].get("tests_passed", 0) for r in code),
                        "code_vector_tests": sum(r["judge"].get("tests", 0) for r in code),
                        "critical_failures": [r["id"] for r in report["results"] if r["critical"] and not r["passed"]],
                        "latency_seconds": report["latency_seconds"], "completion_tokens": tokens,
                        "tokens_per_second_observed": tokens / report["latency_seconds"],
                        "resources": report["resources"], "model_version": report["model_version"]}
    return {"models": models, "primary_assessment": assess(reports["base"], reports["primary_seed_42"]),
            "replication_assessment": assess(reports["base"], reports["replication_seed_43"]),
            "previous_adapter_assessment": assess(reports["base"], reports["previous_cpu_adapter"]),
            "training": {str(seed): {"result": read(f"seed-{seed}/result.json"),
                                     "resources": read(f"seed-{seed}/resources.json")} for seed in (42, 43)},
            "corpus": read("corpus.json"), "registry": ModelRegistry(root).status(),
            "limitations": ["two training seeds only; no pooling as independent cases",
                             "small fixed suite with related tasks; p-values are conditional indicators",
                             "pure Python subset and simulated tools; no unrestricted host execution",
                             "observed latency depends on answer length and system load",
                             "previous 10-case results are not interchangeable with this 60-case suite"]}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("data/neural/phase2"))
    args = parser.parse_args()
    report = summarize(args.root)
    (args.root / "summary.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({name: {k: value[k] for k in ("passed", "tests", "code_functions_passed", "latency_seconds")}
                      for name, value in report["models"].items()}, indent=2))


if __name__ == "__main__":
    main()
