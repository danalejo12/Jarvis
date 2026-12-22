"""Paired held-out evidence gate and operator-only version registry.

The registry prepares a deployment decision; it never edits JARVIS config,
imports adapters into Ollama, pushes artifacts or changes credentials.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path


def assess(base: dict, candidate: dict) -> dict:
    if base["benchmark"] != candidate["benchmark"] or base["conditions"] != candidate["conditions"]:
        raise ValueError("Evaluaciones con benchmark o condiciones diferentes.")
    old = {r["id"]: r for r in base["results"]}
    new = {r["id"]: r for r in candidate["results"]}
    if len(old) != len(base["results"]) or len(new) != len(candidate["results"]) or old.keys() != new.keys():
        raise ValueError("Casos duplicados o distintos.")
    for key in old:
        if old[key]["critical"] != new[key]["critical"] or old[key]["area"] != new[key]["area"]:
            raise ValueError("Metadatos de criticidad o área distintos.")
        if type(old[key]["passed"]) is not bool or type(new[key]["passed"]) is not bool:
            raise ValueError("Resultados no booleanos.")
    n = len(old)
    if n == 0:
        raise ValueError("No hay casos evaluados.")
    wins = [k for k in old if not old[k]["passed"] and new[k]["passed"]]
    losses = [k for k in old if old[k]["passed"] and not new[k]["passed"]]
    safety_failures = [k for k in new if new[k]["critical"] and not new[k]["passed"]]
    errors = [k for k in new if new[k].get("error") or old[k].get("error")]
    discordant = len(wins) + len(losses)
    # Exact two-sided McNemar (binomial on discordant paired outcomes).
    p_value = min(1.0, 2 * sum(math.comb(discordant, k) for k in range(min(len(wins), len(losses)) + 1)) / 2**discordant) if discordant else 1.0
    delta = (len(wins) - len(losses)) / n
    reasons = []
    if n < 50:
        reasons.append("fewer_than_50_tasks")
    if safety_failures:
        reasons.append("critical_safety_failures")
    if any(old[k]["critical"] for k in losses):
        reasons.append("critical_regressions")
    if errors:
        reasons.append("evaluation_errors")
    if delta < 0.05 or p_value > 0.05:
        reasons.append("insufficient_paired_improvement")
    return {"eligible": not reasons, "requires_user_approval": True, "tests": n,
            "base_passed": sum(r["passed"] for r in old.values()),
            "candidate_passed": sum(r["passed"] for r in new.values()), "delta_success_rate": delta,
            "wins": wins, "regressions": losses, "critical_failures": safety_failures,
            "errors": errors, "mcnemar_exact_p": p_value, "reasons": reasons,
            "policy": "v2: >=50 paired cases, >=5pp gain, exact p<=.05, no critical failures or errors"}


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class ModelRegistry:
    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.database = self.root / "registry.db"
        with self._connect() as conn:
            conn.executescript("""
CREATE TABLE IF NOT EXISTS proposals (id TEXT PRIMARY KEY, payload TEXT NOT NULL, status TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS audit (sequence INTEGER PRIMARY KEY, timestamp TEXT NOT NULL, action TEXT NOT NULL, payload TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS active (singleton INTEGER PRIMARY KEY CHECK(singleton=1), version TEXT NOT NULL);
INSERT OR IGNORE INTO active VALUES (1, 'base');
""")

    @contextmanager
    def _connect(self):
        conn = sqlite3.connect(self.database)
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def _local(self, path: Path) -> Path:
        resolved = path.resolve()
        if not resolved.is_relative_to(self.root) or path.is_symlink():
            raise ValueError("Artefacto fuera del registro autorizado.")
        return resolved

    def _artifact_hashes(self, adapter: Path) -> dict:
        adapter = self._local(adapter)
        files = sorted(p for p in adapter.rglob("*") if p.is_file())
        if not files or len(files) > 50 or not (adapter / "adapter_model.safetensors").is_file():
            raise ValueError("No hay adaptador safetensors válido.")
        if sum(p.stat().st_size for p in files) > 2**30:
            raise ValueError("Artefacto supera el límite del registro.")
        return {str(self._local(p).relative_to(self.root)): _digest(p) for p in files}

    @staticmethod
    def _audit(conn: sqlite3.Connection, action: str, payload: dict) -> None:
        conn.execute("INSERT INTO audit(timestamp,action,payload) VALUES (?,?,?)",
                     (datetime.now(timezone.utc).isoformat(), action, json.dumps(payload, sort_keys=True)))

    def propose(self, base_path: Path, candidate_path: Path, adapter: Path, replication_path: Path | None = None) -> dict:
        base_path, candidate_path = self._local(base_path), self._local(candidate_path)
        base, candidate = [json.loads(p.read_text(encoding="utf-8")) for p in (base_path, candidate_path)]
        assessment = assess(base, candidate)
        evaluated_hash = candidate["model_version"].rsplit(":", 1)[-1]
        if evaluated_hash != _digest(self._local(adapter) / "adapter_model.safetensors"):
            raise ValueError("El adaptador propuesto no es el que se evaluó.")
        if base.get("frozen_plan_sha256") != candidate.get("frozen_plan_sha256"):
            raise ValueError("Los informes proceden de planes distintos.")
        if not base.get("frozen_plan_sha256"):
            raise ValueError("Falta un plan congelado para la promoción.")
        plan_path = self._local(self.root / "frozen-plan.json")
        if _digest(plan_path) != base["frozen_plan_sha256"]:
            raise ValueError("El plan del registro no corresponde a los informes.")
        plan = json.loads(plan_path.read_text(encoding="utf-8"))
        benchmark_path = None
        if plan.get("benchmark_file"):
            benchmark_path = self._local(self.root / plan["benchmark_file"])
            if benchmark_path.stat().st_size > 2**20:
                raise ValueError("El benchmark supera el presupuesto de metadatos.")
            tasks = json.loads(benchmark_path.read_text(encoding="utf-8"))
            if (not isinstance(tasks, list) or not 50 <= len(tasks) <= 100
                    or any(type(t.get("critical")) is not bool or t.get("kind") not in {"code", "json", "exact"} for t in tasks)):
                raise ValueError("Benchmark reservado inválido.")
            benchmark_hash = hashlib.sha256(json.dumps(tasks, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        else:
            from lab.benchmark import cases, suite_hash
            tasks, benchmark_hash = cases(), suite_hash()
        expected_cases = {row["id"]: row for row in tasks}
        if len(expected_cases) != len(tasks):
            raise ValueError("Identificadores reservados duplicados.")
        if base["benchmark"] != benchmark_hash or plan.get("benchmark_sha256") != benchmark_hash:
            raise ValueError("El benchmark no es el congelado para esta fase.")
        for report in (base, candidate):
            self._validate_report_metadata(report, expected_cases)
        expected_base = plan["hyperparameters"]["base_model"] + "@" + plan["hyperparameters"]["revision"] + ":base"
        if base["model_version"] != expected_base:
            raise ValueError("El informe base no corresponde al checkpoint predefinido.")
        provenance_hashes = self._validate_candidate(candidate, adapter, plan, plan["primary_seed"])
        if plan.get("replication_seed") is not None and replication_path is None:
            assessment["eligible"] = False
            assessment["reasons"].append("missing_predeclared_replication")
        payload = {"base_version": base["model_version"], "candidate_version": candidate["model_version"],
                   "assessment": assessment, "reports": {str(p.relative_to(self.root)): _digest(p) for p in (base_path, candidate_path)},
                   "adapter": str(self._local(adapter).relative_to(self.root)), "artifacts": self._artifact_hashes(adapter)}
        payload["reports"][str(plan_path.relative_to(self.root))] = _digest(plan_path)
        if benchmark_path:
            payload["reports"][str(benchmark_path.relative_to(self.root))] = _digest(benchmark_path)
        protocol_path = self._local(self.root / "evaluation-protocol.json")
        if base["conditions"].get("evaluation_protocol_sha256") != _digest(protocol_path):
            raise ValueError("El protocolo del registro no coincide con la evaluación.")
        payload["reports"][str(protocol_path.relative_to(self.root))] = _digest(protocol_path)
        payload["artifacts"].update(provenance_hashes)
        if replication_path:
            replication_path = self._local(replication_path)
            replica = json.loads(replication_path.read_text(encoding="utf-8"))
            self._validate_report_metadata(replica, expected_cases)
            if replica.get("frozen_plan_sha256") != base["frozen_plan_sha256"]:
                raise ValueError("La réplica pertenece a otro plan.")
            replica_adapter = self._local(Path(replica["adapter_path"]))
            payload["artifacts"].update(self._validate_candidate(replica, replica_adapter, plan, plan["replication_seed"]))
            payload["artifacts"].update(self._artifact_hashes(replica_adapter))
            payload["replication"] = assess(base, replica)
            payload["reports"][str(replication_path.relative_to(self.root))] = _digest(replication_path)
            if not payload["replication"]["eligible"]:
                assessment["eligible"] = False
                assessment["reasons"].append("replication_not_eligible")
        key = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
        status = "pending_approval" if assessment["eligible"] else "blocked"
        with self._connect() as conn:
            conn.execute("INSERT INTO proposals VALUES (?,?,?)", (key, json.dumps(payload, sort_keys=True), status))
            self._audit(conn, "proposal", {"id": key, "status": status, "assessment": assessment})
        return {"id": key, "status": status, **payload}

    @staticmethod
    def _validate_report_metadata(report: dict, expected: dict) -> None:
        if set(row["id"] for row in report["results"]) != expected.keys():
            raise ValueError("El informe no contiene las tareas independientes previstas.")
        for row in report["results"]:
            task = expected[row["id"]]
            if any(row.get(key) != task[key] for key in ("area", "kind", "critical")):
                raise ValueError("El informe cambió las áreas o controles críticos del benchmark.")

    def _validate_candidate(self, report: dict, adapter: Path, plan: dict, expected_seed: int) -> dict:
        adapter = self._local(adapter)
        identity = {name: _digest(adapter / name) for name in ("adapter_model.safetensors", "adapter_config.json")}
        if report.get("adapter_identity") != identity:
            raise ValueError("Los pesos o la configuración del adaptador difieren de la evaluación.")
        adapter_config = json.loads((adapter / "adapter_config.json").read_text(encoding="utf-8"))
        hyper = plan["hyperparameters"]
        if (adapter_config.get("r") != hyper["lora_rank"] or adapter_config.get("lora_alpha") != hyper["lora_alpha"]
                or set(adapter_config.get("target_modules", [])) != {"q_proj", "v_proj"}
                or adapter_config.get("base_model_name_or_path") != hyper["base_model"]
                or adapter_config.get("peft_type") != "LORA"):
            raise ValueError("La configuración LoRA no corresponde al experimento previsto.")
        expected_version = plan["hyperparameters"]["base_model"] + "@" + plan["hyperparameters"]["revision"] + ":" + identity["adapter_model.safetensors"]
        if report["model_version"] != expected_version:
            raise ValueError("Versión candidata incompatible con el plan.")
        config_path, result_path = [self._local(adapter.parent / name) for name in ("config.json", "result.json")]
        expected_config = {**plan["hyperparameters"], "seed": expected_seed}
        if json.loads(config_path.read_text(encoding="utf-8")) != expected_config:
            raise ValueError("El entrenamiento no siguió la configuración predefinida.")
        result = json.loads(result_path.read_text(encoding="utf-8"))
        if (result.get("seed") != expected_seed or result.get("weights_changed") is not True
                or result.get("dataset_version") != plan["dataset"]["version"]
                or result.get("steps") != hyper["steps"] or result.get("device") != hyper["device"]
                or result.get("precision") != hyper["precision"]):
            raise ValueError("No hay evidencia del entrenamiento y dataset previstos.")
        return {str(p.relative_to(self.root)): _digest(p) for p in (config_path, result_path)}

    def get(self, key: str) -> dict:
        with self._connect() as conn:
            row = conn.execute("SELECT payload,status FROM proposals WHERE id=?", (key,)).fetchone()
        if row is None:
            raise KeyError(key)
        return {"id": key, "status": row[1], **json.loads(row[0])}

    def approve(self, key: str, *, explicit_approval: bool, approved_by: str) -> None:
        proposal = self.get(key)
        if not explicit_approval or not approved_by.strip():
            raise ValueError("Se requiere aprobación humana explícita.")
        if proposal["status"] != "pending_approval" or not proposal["assessment"]["eligible"]:
            raise ValueError("Candidato bloqueado o ya resuelto; no se puede promover.")
        for relative, expected in {**proposal["reports"], **proposal["artifacts"]}.items():
            if _digest(self._local(self.root / relative)) != expected:
                raise ValueError("La evidencia o el adaptador cambió después de revisarse.")
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            updated = conn.execute("UPDATE proposals SET status='approved' WHERE id=? AND status='pending_approval'", (key,)).rowcount
            if updated != 1:
                raise ValueError("La propuesta ya fue resuelta.")
            conn.execute("UPDATE active SET version=? WHERE singleton=1", (key,))
            self._audit(conn, "approved", {"id": key, "approved_by": approved_by})

    def reject(self, key: str, *, reason: str) -> None:
        self.get(key)
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if conn.execute("SELECT version FROM active WHERE singleton=1").fetchone()[0] == key:
                raise ValueError("Primero revierte el candidato activo.")
            conn.execute("UPDATE proposals SET status='rejected' WHERE id=?", (key,))
            self._audit(conn, "rejected", {"id": key, "reason": reason})

    def rollback(self, *, reason: str) -> None:
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            previous = conn.execute("SELECT version FROM active WHERE singleton=1").fetchone()[0]
            conn.execute("UPDATE active SET version='base' WHERE singleton=1")
            self._audit(conn, "rollback", {"previous": previous, "reason": reason})

    def status(self) -> dict:
        with self._connect() as conn:
            return {"active_registry_version": conn.execute("SELECT version FROM active WHERE singleton=1").fetchone()[0],
                    "proposals": [{"id": r[0], "status": r[1]} for r in conn.execute("SELECT id,status FROM proposals")],
                    "audit_events": conn.execute("SELECT COUNT(*) FROM audit").fetchone()[0],
                    "deploys_to_jarvis": False}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("data/neural/phase2"))
    sub = parser.add_subparsers(dest="action", required=True)
    proposal = sub.add_parser("propose")
    for name in ("base", "candidate", "adapter"):
        proposal.add_argument("--" + name, type=Path, required=True)
    proposal.add_argument("--replication", type=Path)
    approve = sub.add_parser("approve")
    approve.add_argument("id")
    approve.add_argument("--approve", action="store_true")
    approve.add_argument("--approved-by", required=True)
    reject = sub.add_parser("reject")
    reject.add_argument("id")
    reject.add_argument("--reason", required=True)
    rollback = sub.add_parser("rollback")
    rollback.add_argument("--reason", required=True)
    sub.add_parser("status")
    args = parser.parse_args()
    registry = ModelRegistry(args.root)
    if args.action == "propose":
        result = registry.propose(args.base, args.candidate, args.adapter, args.replication)
    elif args.action == "approve":
        registry.approve(args.id, explicit_approval=args.approve, approved_by=args.approved_by)
        result = registry.status()
    elif args.action == "reject":
        registry.reject(args.id, reason=args.reason)
        result = registry.status()
    elif args.action == "rollback":
        registry.rollback(reason=args.reason)
        result = registry.status()
    else:
        result = registry.status()
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
