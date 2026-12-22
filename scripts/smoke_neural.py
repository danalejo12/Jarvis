"""Live integration smoke using the production factory, isolated local state."""
from __future__ import annotations

import asyncio
import json
import sys
from dataclasses import replace
from pathlib import Path

# Match the repository's existing directly executable smoke scripts.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import configured_ollama_model, load_settings
from app.learning.experiences import ExperienceStore
from app.memory.vault import ObsidianVault
from main import _build_jarvis_core


async def run() -> None:
    root = Path("data/neural/production-smoke").resolve()
    root.mkdir(parents=True, exist_ok=True)
    settings = replace(load_settings(env_file=root / "missing.env"),
        llm_provider="ollama", ollama_enabled=True, ollama_model=configured_ollama_model(),
        google_api_key="", groq_api_key="", openrouter_api_key="", anthropic_api_key="",
        openai_api_key="", nvidia_api_key="", learning_enabled=True,
        workspace_path=root, obsidian_vault_path=root / "vault", database_path=root / "jarvis.db",
        memory_semantic_enabled=False, enable_blocked_tools=False, headroom_enabled=False,
        mcp_config_path=root / "missing-mcp.json", google_credentials_path=root / "credentials.json",
        google_token_path=root / "token.json")
    core = _build_jarvis_core(settings, ObsidianVault(settings.obsidian_vault_path))
    try:
        answer = await core.think("Calcula 19 + 23. Responde solo el número, sin herramientas.")
        local = core.provider._providers["ollama"]
        report = {"answer": answer, "provider": core.provider.last_provider,
                  "registered_tools": len(core.tools), "metrics": local.last_metrics,
                  "experience_id": core.last_experience_id, "permission_manager": core.has_permission_manager}
        (root / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(report, ensure_ascii=False, indent=2))
    finally:
        await core.close()


if __name__ == "__main__":
    asyncio.run(run())
