"""Exercise a local model -> real file tool -> final answer without private data."""
from __future__ import annotations

import argparse
import ast
import asyncio
import json
from pathlib import Path
import tempfile
import time

from app.ai.context import ConversationContext
from app.ai.jarvis_core import JarvisCore
from app.ai.providers.ollama_provider import OllamaProvider
from app.ai.routing.router import ModelRouter
from app.core.config import configured_ollama_model
from app.database.db import init_db
from app.security.audit import AuditLogger
from app.security.confirmation import AutoDenyConfirmationProvider
from app.security.file_policy import FileAccessPolicy
from app.security.permissions import PermissionManager
from app.tools.files import ReadFileTool


async def check(model: str, timeout: float, *, followup: bool = False) -> dict:
    project = Path(__file__).resolve().parents[1]
    tree = ast.parse((project / "main.py").read_text(encoding="utf-8"))
    prompt = next(ast.literal_eval(node.value) for node in tree.body
                  if isinstance(node, ast.Assign) and any(
                      isinstance(target, ast.Name) and target.id == "LOCAL_SYSTEM_PROMPT"
                      for target in node.targets))
    events = []
    report = {"model": model, "followup": followup, "events": events, "passed": False}
    started = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="jarvis-proof-") as directory:
        root = Path(directory)
        probe = root / "probe.txt"
        probe.write_text("Numero de verificacion: 42719.", encoding="utf-8")
        database = root / "probe.db"
        init_db(database)
        provider = OllamaProvider(model, system_prompt=prompt, timeout=timeout, retries=0)
        router = ModelRouter({"ollama": provider}, primary="ollama", allow_external_fallback=False)
        tool = ReadFileTool(policy=FileAccessPolicy((root,)))
        context = ConversationContext(database)
        if followup:
            context.add_user_message("Historia de prueba que no cabe en el contexto. " * 1000)
            context.add_assistant_message(f"Para consultar el archivo, la herramienta es leer_archivo con ruta {probe}.")
        core = JarvisCore(router, context, tools={tool.name: tool},
                          permission_manager=PermissionManager(AutoDenyConfirmationProvider(), AuditLogger(database)),
                          max_tool_iterations=3)

        async def finished(name: str, success: bool, result: str) -> None:
            event = {"name": name, "success": success, "seconds": round(time.monotonic() - started, 2),
                     "fixture_number_present": "42719" in result}
            events.append(event)
            print(json.dumps(event), flush=True)

        core.on_tool_finished = finished
        print("LOCAL_ROUNDTRIP_STARTED", flush=True)
        try:
            question = "ejecyala tu" if followup else f"Lee el archivo {probe} y responde solo el numero que contiene."
            answer = await core.think(question)
            report.update(answer=answer, passed=(len(events) == 1 and events[0]["success"]
                                                and events[0]["fixture_number_present"] and "42719" in answer))
        except Exception as exc:
            # No prompts, arbitrary file data or exception messages in the artifact.
            report["error_type"] = type(exc).__name__
        report.update(seconds=round(time.monotonic() - started, 2), metrics=provider.last_metrics)
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", default=configured_ollama_model())
    parser.add_argument("--timeout", type=float, default=90)
    parser.add_argument("--followup", action="store_true", help="Reproduce 'ejecyala tu' después de un antecedente.")
    args = parser.parse_args()
    report = asyncio.run(check(args.model, args.timeout, followup=args.followup))
    name = "tool-execution-followup.json" if args.followup else "tool-execution-roundtrip.json"
    output = Path(__file__).resolve().parents[1] / "logs" / name
    output.parent.mkdir(exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False), flush=True)
    raise SystemExit(0 if report["passed"] else 1)


if __name__ == "__main__":
    main()
