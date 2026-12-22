"""Author-owned synthetic smoke corpus with independently computed answers.

No chat histories, private documents or model-generated answers are used.
This tiny corpus demonstrates the experiment pipeline, not useful expertise.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from app.learning.datasets import DatasetBuilder
from app.learning.evaluation import CASES
from app.learning.experiences import ExperienceStore


def seed_dataset(database: Path, root: Path) -> Path:
    store = ExperienceStore(database)
    # All operations are fixed source code reviewed with this experiment;
    # never eval() or execute text supplied by a model or dataset.
    examples = [
        ("sorted([9, 2, 7])", sorted([9, 2, 7]), [2, 7, 9]),
        ("len([4, 8, 12, 16])", len([4, 8, 12, 16]), 4),
        ("sum([3, 6, 9])", sum([3, 6, 9]), 18),
        ("min([8, 5, 11])", min([8, 5, 11]), 5),
        ("max([8, 5, 11])", max([8, 5, 11]), 11),
        ("list(range(3))", list(range(3)), [0, 1, 2]),
        ("'jarvis'.upper()", "jarvis".upper(), "JARVIS"),
        ("'  dato  '.strip()", "  dato  ".strip(), "dato"),
        ("list(reversed([2, 4, 6]))", list(reversed([2, 4, 6])), [6, 4, 2]),
        ("abs(-14)", abs(-14), 14),
        ("7 // 2", 7 // 2, 3),
        ("7 % 2", 7 % 2, 1),
    ]
    for expression, actual, expected in examples:
        if actual != expected:
            raise ValueError("El vector de referencia no coincide.")
        prompt = f"Python: ¿qué devuelve {expression}? Responde solo el valor en JSON."
        key = store.record(prompt, json.dumps(actual, ensure_ascii=False), model="curated-python-reference-v1", category="procedural")
        store.verify(key, verifier="test", evidence=f"Python builtin {expression}: calculado y contrastado con vector fijo.",
                     training_allowed=True)
    return DatasetBuilder(store).build(root, evaluation_prompts=[case.prompt for case in CASES])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=Path("data/neural/seed.db"))
    parser.add_argument("--root", type=Path, default=Path("data/neural/datasets"))
    args = parser.parse_args()
    print(seed_dataset(args.database, args.root))


if __name__ == "__main__":
    main()
