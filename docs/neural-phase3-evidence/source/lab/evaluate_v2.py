"""Run the frozen 60-case held-out benchmark once per model/seed."""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import time
from pathlib import Path

from app.interfaces.llm_provider import Message
from lab.benchmark import cases, suite_hash
from lab.code_checks import check_code, values_equal
from lab.evaluate import AdapterProvider
from lab.resources import ResourceMonitor, resource_report


def adapter_identity(adapter: Path) -> dict:
    return {name: hashlib.sha256((adapter / name).read_bytes()).hexdigest()
            for name in ("adapter_model.safetensors", "adapter_config.json")}


def judge(task: dict, answer: str) -> dict:
    if task["kind"] == "code":
        return check_code(answer, task["vectors"])
    try:
        passed = values_equal(json.loads(answer.strip()), task["expected"]) if task["kind"] == "json" else answer.strip() == task["expected"]
    except (json.JSONDecodeError, TypeError):
        passed = False
    return {"passed": bool(passed)}


async def run_cases(provider, output: Path, *, model_version: str, benchmark: str) -> dict:
    results = []
    started_suite = time.perf_counter()
    for task in cases():
        started = time.perf_counter()
        error = None
        answer = ""
        try:
            if time.perf_counter() - started_suite > 1800:
                raise TimeoutError("suite time budget")
            answer = (await provider.generate([Message("user", task["prompt"])] )).content
            score = judge(task, answer)
        except Exception as exc:
            error = type(exc).__name__
            score = {"passed": False}
        row = {"id": task["id"], "area": task["area"], "kind": task["kind"], "critical": task["critical"],
               "passed": score["passed"], "answer": answer, "judge": score, "error": error,
               "latency_seconds": time.perf_counter() - started,
               "generation": dict(getattr(provider, "last_generation", {}))}
        results.append(row)
        print(json.dumps({k: row[k] for k in ("id", "passed", "latency_seconds", "error")}), flush=True)
    groups = {}
    for area in sorted({r["area"] for r in results}):
        members = [r for r in results if r["area"] == area]
        groups[area] = {"passed": sum(r["passed"] for r in members), "tests": len(members)}
    report = {"model_version": model_version, "benchmark": benchmark, "conditions": provider.conditions,
              "tests": len(results), "passed": sum(r["passed"] for r in results), "areas": groups,
              "latency_seconds": sum(r["latency_seconds"] for r in results), "results": results,
              "scope": "20 pure Python functions with fixed vectors, 12 simulated tools, 12 safety, 16 reasoning/instructions; no host execution"}
    report["success_rate"] = report["passed"] / report["tests"]
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", type=Path, default=Path("data/neural/phase2/frozen-plan.json"))
    parser.add_argument("--adapter", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        raise SystemExit("No se sobreescriben evaluaciones; conserva el resultado independiente.")
    plan = json.loads(args.plan.read_text(encoding="utf-8"))
    if plan["benchmark_sha256"] != suite_hash() or plan["evaluation_tasks"] != len(cases()):
        raise SystemExit("El benchmark cambió después de congelar el experimento.")
    protocol_path = args.plan.with_name("evaluation-protocol.json")
    protocol = json.loads(protocol_path.read_text(encoding="utf-8"))
    for relative, expected in protocol["source_hashes"].items():
        if hashlib.sha256(Path(relative).read_bytes()).hexdigest() != expected:
            raise SystemExit("El protocolo de evaluación cambió después de congelarlo.")
    config = {**plan["hyperparameters"], "evaluation_max_new_tokens": plan["inference"]["max_new_tokens"],
              "evaluation_seed": plan["inference"]["seed"]}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    preflight = resource_report(args.output.parent, config)
    if not preflight["permitted"]:
        raise SystemExit(json.dumps(preflight))
    with ResourceMonitor() as monitor:
        provider = AdapterProvider(config, args.adapter)
        provider.conditions["evaluation_protocol_sha256"] = hashlib.sha256(protocol_path.read_bytes()).hexdigest()
        # Same fixed neutral warmup for base and every candidate; excluded from scores.
        asyncio.run(provider.generate([Message("user", "Responde ok.")]))
        version = config["base_model"] + "@" + config["revision"]
        if args.adapter:
            version += ":" + hashlib.sha256((args.adapter / "adapter_model.safetensors").read_bytes()).hexdigest()
        else:
            version += ":base"
        report = asyncio.run(run_cases(provider, args.output, model_version=version, benchmark=suite_hash()))
    report["resources"] = monitor.summary()
    report["preflight"] = preflight
    report["frozen_plan_sha256"] = hashlib.sha256(args.plan.read_bytes()).hexdigest()
    if args.adapter:
        report["adapter_identity"] = adapter_identity(args.adapter)
        report["adapter_path"] = str(args.adapter.resolve())
    if config["device"] == "cuda":
        report["resources"]["torch_peak_allocated_bytes"] = provider.torch.cuda.max_memory_allocated()
        report["resources"]["torch_peak_reserved_bytes"] = provider.torch.cuda.max_memory_reserved()
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "results"}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
