"""Operator-only learning controls: python -m app.learning.cli --help."""
from __future__ import annotations

import argparse
import asyncio
import json
import re
from pathlib import Path

from app.core.config import configured_ollama_model
from app.learning.datasets import DatasetBuilder
from app.learning.evaluation import CASES
from app.learning.experiences import ExperienceStore


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=Path("data/jarvis.db"))
    sub = parser.add_subparsers(dest="action", required=True)
    search = sub.add_parser("search")
    search.add_argument("query")
    show = sub.add_parser("show")
    show.add_argument("id")
    verify = sub.add_parser("verify", help="Confirmar una respuesta revisada personalmente")
    verify.add_argument("id")
    verify.add_argument("--evidence", required=True)
    verify.add_argument("--allow-training", action="store_true")
    update = sub.add_parser("correct")
    update.add_argument("id")
    update.add_argument("--response", required=True)
    delete = sub.add_parser("delete")
    delete.add_argument("id")
    export = sub.add_parser("export")
    export.add_argument("path", type=Path)
    build = sub.add_parser("dataset")
    build.add_argument("root", type=Path)
    smoke = sub.add_parser("smoke", help="Consulta local real, verificación determinista y reinicio")
    smoke.add_argument("--model", default=configured_ollama_model())
    args = parser.parse_args()
    store = ExperienceStore(args.database)
    result = None
    if args.action == "search":
        result = store.search(args.query, verified_only=False, limit=100)
    elif args.action == "show":
        result = store.get(args.id)
    elif args.action == "verify":
        store.verify(args.id, evidence=args.evidence, verifier="user", training_allowed=args.allow_training)
        result = store.get(args.id)
    elif args.action == "correct":
        store.update(args.id, response=args.response)
        result = store.get(args.id)
    elif args.action == "delete":
        store.delete(args.id)
        result = {"deleted": args.id}
    elif args.action == "export":
        result = {"exported": store.export(args.path)}
    elif args.action == "dataset":
        result = {"dataset": str(DatasetBuilder(store).build(args.root, evaluation_prompts=[c.prompt for c in CASES]))}
    elif args.action == "smoke":
        result = asyncio.run(run_smoke(store, args.model))
    print(json.dumps(result, ensure_ascii=False, indent=2))


async def run_smoke(store: ExperienceStore, model: str) -> dict:
    from app.ai.context import ConversationContext
    from app.ai.jarvis_core import JarvisCore
    from app.ai.providers.ollama_provider import OllamaProvider
    from app.ai.routing.router import ModelRouter
    provider = OllamaProvider(model, system_prompt="Responde exactamente lo solicitado, sin explicación ni Markdown.")
    router = ModelRouter({"ollama": provider}, primary="ollama")
    core = JarvisCore(router, ConversationContext(store.database_path), experiences=store)
    prompt = "Calcula 19 + 23. Responde únicamente el número."
    answer = await core.think(prompt)
    verified = bool(re.fullmatch(r"(?:19\s*\+\s*23\s*=\s*)?42[.!]?", answer.strip()))
    key = core.last_experience_id
    if not verified or key is None:
        return {"verified": False, "answer": answer, "metrics": provider.last_metrics}
    store.verify(key, evidence="Smoke independiente: coincidencia exacta con aritmética Python 19 + 23 == 42",
                 verifier="test", training_allowed=False)
    restarted = ExperienceStore(store.database_path)
    core = JarvisCore(router, ConversationContext(store.database_path), experiences=restarted)
    recovered = restarted.search("Calcula")
    second_answer = await core.think("Calcula: ¿qué resultado anterior fue verificado? Responde solo el número.")
    return {"verified": verified, "experience_id": key, "recovered_after_restart": any(r["id"] == key for r in recovered),
            "answer": answer, "retrieval_answer": second_answer, "metrics": provider.last_metrics,
            "training_allowed": False}


if __name__ == "__main__":
    main()
