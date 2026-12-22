"""Immutable, deterministic training/validation artifacts from consented records."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, TYPE_CHECKING

from app.learning.validation import validate_training_text

if TYPE_CHECKING:
    from app.learning.experiences import ExperienceStore


def prompt_hash(prompt: str) -> str:
    return hashlib.sha256(" ".join(prompt.casefold().split()).encode()).hexdigest()


class DatasetBuilder:
    def __init__(self, store: ExperienceStore) -> None:
        self.store = store

    def build(self, root: Path, *, evaluation_prompts: list[str], group_ids: dict[str, str] | None = None,
              allowed_ids: set[str] | None = None) -> Path:
        forbidden = {prompt_hash(p) for p in evaluation_prompts}
        grouped: dict[str, dict[str, Any]] = {}
        excluded = []
        for row in self.store.training_examples():
            if allowed_ids is not None and row["id"] not in allowed_ids:
                excluded.append({"id": row["id"], "reason": "not_selected_for_this_experiment"})
                continue
            try:
                validate_training_text(row["prompt"], row["response"], row["evidence"])
            except ValueError:
                excluded.append({"id": row["id"], "reason": "unsafe_or_private"})
                continue
            if row.get("verifier") not in {"user", "test", "external"} or row.get("verified") != 1:
                excluded.append({"id": row["id"], "reason": "missing_independent_verification"})
                continue
            key = prompt_hash(row["prompt"])
            if key in forbidden:
                raise ValueError("Contaminación: un ejemplo coincide con evaluación reservada.")
            sample = {"id": row["id"], "prompt": row["prompt"], "response": row["response"],
                      "evidence": row["evidence"], "verifier": row["verifier"], "training_allowed": True,
                      "group": (group_ids or {}).get(row["id"], key)}
            if key in grouped and grouped[key]["response"] != row["response"]:
                raise ValueError("Respuestas contradictorias para la misma instrucción.")
            grouped[key] = sample
        samples = [grouped[key] for key in sorted(grouped)]
        if len(samples) < 3:
            raise ValueError("Se necesitan al menos tres instrucciones autorizadas distintas.")
        raw = json.dumps(samples, sort_keys=True, ensure_ascii=False).encode()
        version = hashlib.sha256(raw).hexdigest()
        target = root / version[:16]
        target.mkdir(parents=True, exist_ok=False)
        # Group by normalized prompt before splitting; no duplicates across partitions.
        groups = sorted({r["group"] for r in samples}, key=prompt_hash)
        if len(groups) < 2:
            raise ValueError("Se requieren al menos dos grupos independientes.")
        validation_groups: set[str] = set()
        for group in groups[:-1]:
            validation_groups.add(group)
            if sum(r["group"] in validation_groups for r in samples) >= max(1, len(samples) // 5):
                break
        validation = [r for r in samples if r["group"] in validation_groups]
        train = [r for r in samples if r["group"] not in validation_groups]
        files = {}
        for name, rows in (("train", train), ("validation", validation)):
            content = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
            with (target / f"{name}.jsonl").open("w", encoding="utf-8", newline="\n") as handle:
                handle.write(content)
            files[f"{name}.jsonl"] = hashlib.sha256(content.encode()).hexdigest()
        manifest = {"version": version, "train": len(train), "validation": len(validation),
                    "files": files, "source_ids": [r["id"] for r in samples],
                    "evaluation_prompt_hashes": sorted(forbidden),
                    "consent": "verified_and_explicitly_authorized", "format": 2,
                    "split": "normalized_prompt_and_family_groups", "excluded": excluded}
        (target / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        return target


def read_dataset(path: Path) -> tuple[dict, dict[str, list[dict]]]:
    manifest = json.loads((path / "manifest.json").read_text(encoding="utf-8"))
    partitions = {}
    hashes: set[str] = set()
    forbidden = set(manifest["evaluation_prompt_hashes"])
    group_partitions: dict[str, str] = {}
    for name in ("train", "validation"):
        content = (path / f"{name}.jsonl").read_text(encoding="utf-8")
        if hashlib.sha256(content.encode()).hexdigest() != manifest["files"][f"{name}.jsonl"]:
            raise ValueError("Dataset modificado después de versionarlo.")
        rows = [json.loads(line) for line in content.splitlines() if line.strip()]
        if not rows or len(rows) != manifest[name]:
            raise ValueError("Partición vacía o recuento inválido.")
        for row in rows:
            validate_training_text(row["prompt"], row["response"], row["evidence"])
            if row.get("verifier") not in {"user", "test", "external"}:
                raise ValueError("Falta evidencia de verificación independiente.")
            if manifest.get("format", 1) >= 2:
                group = row["group"]
                if group in group_partitions and group_partitions[group] != name:
                    raise ValueError("Un grupo aparece en entrenamiento y validación.")
                group_partitions[group] = name
            key = prompt_hash(row["prompt"])
            if key in hashes or key in forbidden or row["training_allowed"] is not True:
                raise ValueError("Contaminación, duplicado o consentimiento inválido.")
            hashes.add(key)
        partitions[name] = rows
    return manifest, partitions
