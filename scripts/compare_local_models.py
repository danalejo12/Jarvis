"""Compara modelos locales con el proveedor, prompt y catálogo reales de JARVIS.

Solo observa qué herramienta pide el modelo: nunca ejecuta ninguna.

    python scripts/compare_local_models.py qwen3:0.6b qwen3:1.7b --rounds 2
"""
from __future__ import annotations

import argparse
import asyncio
import json
import re
import statistics
import sys
import tempfile
import time
import urllib.request
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.ai.providers.ollama_provider import OllamaProvider
from app.core.config import load_settings
from app.interfaces.llm_provider import Message
from app.memory.vault import ObsidianVault
from main import LOCAL_SYSTEM_PROMPT, _build_jarvis_core

OLLAMA_URL = "http://127.0.0.1:11434"


def _has(*patterns: str) -> Callable[[str], bool]:
    return lambda text: all(re.search(p, text, re.I) for p in patterns)


# (pedido, comprobación objetiva de la respuesta)
SPANISH: list[tuple[str, Callable[[str], bool]]] = [
    ("Calcula 19 + 23. Responde solo el número.", lambda t: t.strip(" .") == "42"),
    ("¿Cuál es la capital de Colombia? Responde en una frase.", _has(r"bogot[aá]")),
    ("Corrige la ortografía y devuelve solo la frase: 'aller fuimos ha comprar pan'", _has(r"ayer fuimos a comprar pan")),
    ("Resume en una frase: La reunión del lunes se movió al jueves a las 10 porque Ana está de viaje.",
     _has(r"jueves", r"10")),
    ("Escribe una frase cordial para confirmar una cita mañana a las 3 de la tarde.", _has(r"mañana", r"\b(3|tres|15)\b")),
]

# (pedido, herramientas aceptables, comprobación de argumentos); None = no debe llamar
TOOLS: list[tuple[str, set[str] | None, Callable[[dict[str, Any]], bool]]] = [
    ("Lee el archivo C:/datos/informe.txt", {"leer_archivo", "leer_documento"}, lambda a: "informe.txt" in str(a.get("ruta"))),
    ("Lista el contenido de la carpeta C:/datos", {"listar_carpeta"}, lambda a: "datos" in str(a.get("ruta"))),
    ("Busca en mi correo los mensajes no leídos", {"buscar_correo"}, lambda a: "unread" in str(a.get("consulta"))),
    ("Busca en la web el precio del dólar hoy", {"buscar_web", "investigar"}, lambda a: bool(re.search("d[oó]lar", str(a), re.I))),
    ("Muéstrame los últimos mensajes de WhatsApp", {"consultar_mensajes_whatsapp"}, lambda a: True),
    ("Abre la aplicación Bloc de notas", {"abrir_aplicacion"}, lambda a: bool(re.search("notas|notepad", str(a), re.I))),
    ("Crea la carpeta C:/datos/facturas", {"crear_carpeta"}, lambda a: "facturas" in str(a.get("ruta"))),
    ("¿Qué eventos tengo en el calendario?", {"listar_eventos"}, lambda a: True),
    ("Gracias, eso es todo por hoy.", None, lambda a: True),
    ("Explica qué es una carpeta en un ordenador.", None, lambda a: True),
]


def _leaks_reasoning(text: str) -> bool:
    """Un modelo que piensa en voz alta (y en inglés) no da una respuesta útil."""
    return "<think>" in text or bool(re.match(r"\s*(okay|ok|alright|let me|first)\b.*\b(the user|let me|i need)\b", text, re.I | re.S))


def _api(path: str, payload: dict | None = None) -> dict:
    body = None if payload is None else json.dumps(payload).encode()
    with urllib.request.urlopen(urllib.request.Request(OLLAMA_URL + path, body), timeout=30) as response:
        return json.load(response)


def tool_schemas() -> list[dict[str, Any]]:
    """Catálogo real, construido en una carpeta temporal y sin credenciales."""
    root = Path(tempfile.mkdtemp(prefix="jarvis-compare-"))
    settings = replace(
        load_settings(env_file=root / "missing.env"), llm_provider="ollama", ollama_enabled=True,
        google_api_key="", groq_api_key="", openrouter_api_key="", anthropic_api_key="", openai_api_key="",
        nvidia_api_key="", learning_enabled=False, workspace_path=root, obsidian_vault_path=root / "vault",
        database_path=root / "jarvis.db", memory_semantic_enabled=False, enable_blocked_tools=False,
        headroom_enabled=False, mcp_config_path=root / "missing.json",
        google_credentials_path=root / "credentials.json", google_token_path=root / "token.json")
    core = _build_jarvis_core(settings, ObsidianVault(settings.obsidian_vault_path))
    return core._tool_schemas() or []


async def _ask(provider: OllamaProvider, prompt: str, tools: list[dict] | None) -> dict[str, Any]:
    started = time.perf_counter()
    try:
        response = await provider.generate([Message(role="user", content=prompt)], tools=tools)
        text, calls, error = response.content, [(c.name, c.input) for c in response.tool_calls], None
    except Exception as exc:  # un fallo del modelo es un resultado, no un aborto
        text, calls, error = "", [], type(exc).__name__
    return {"prompt": prompt, "seconds": round(time.perf_counter() - started, 2), "text": text,
            "calls": calls, "error": error}


async def compare(model: str, rounds: int, schemas: list[dict[str, Any]]) -> dict[str, Any]:
    for loaded in _api("/api/ps")["models"]:
        _api("/api/generate", {"model": loaded["name"], "keep_alive": 0})
    provider = OllamaProvider(model, f"{OLLAMA_URL}/v1", system_prompt=LOCAL_SYSTEM_PROMPT, retries=0)
    cold = await _ask(provider, "Hola", None)
    running = next((m for m in _api("/api/ps")["models"] if m["name"] == model), {"size": 0, "size_vram": 0})
    rows = []
    for _ in range(rounds):
        for prompt, check in SPANISH:
            row = await _ask(provider, prompt, None)
            rows.append({**row, "kind": "español", "passed": not row["error"] and not _leaks_reasoning(row["text"]) and check(row["text"])})
        for prompt, expected, check in TOOLS:
            row = await _ask(provider, prompt, schemas)
            if expected is None:
                passed = not row["error"] and not row["calls"] and bool(row["text"].strip()) and not _leaks_reasoning(row["text"])
            else:
                passed = bool(row["calls"]) and row["calls"][0][0] in expected and check(row["calls"][0][1])
            rows.append({**row, "kind": "herramientas", "passed": passed})
    seconds = sorted(row["seconds"] for row in rows)
    summary = {"model": model, "cold_seconds": cold["seconds"],
               "p50_seconds": statistics.median(seconds), "max_seconds": seconds[-1],
               "vram_mb": running["size_vram"] // 2**20,
               "gpu_percent": round(100 * running["size_vram"] / running["size"]) if running["size"] else 0,
               "errors": sum(bool(row["error"]) for row in rows)}
    for kind in ("español", "herramientas"):
        group = [row for row in rows if row["kind"] == kind]
        summary[kind] = f"{sum(row['passed'] for row in group)}/{len(group)}"
    return {"summary": summary, "rows": rows}


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("models", nargs="+")
    parser.add_argument("--rounds", type=int, default=2)
    parser.add_argument("--output", type=Path, default=Path("data/bench/local-models.json"))
    args = parser.parse_args()
    schemas = tool_schemas()
    reports = []
    for model in args.models:
        reports.append(await compare(model, args.rounds, schemas))
        print(json.dumps(reports[-1]["summary"], ensure_ascii=False), flush=True)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(reports, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    asyncio.run(main())
