"""Use the real production composition with an isolated DB/vault/workspace."""
from dataclasses import replace
import json

import httpx

from app.core.config import load_settings
from app.memory.vault import ObsidianVault
from main import _build_jarvis_core


async def test_real_core_prompt_and_registry_fit_local_budget(tmp_path):
    settings = replace(load_settings(env_file=tmp_path / "missing.env"),
        llm_provider="ollama", ollama_enabled=True, ollama_model="qwen3:0.6b",
        google_api_key="", groq_api_key="", openrouter_api_key="", anthropic_api_key="",
        openai_api_key="", nvidia_api_key="", learning_enabled=True,
        workspace_path=tmp_path, obsidian_vault_path=tmp_path / "vault",
        database_path=tmp_path / "jarvis.db", memory_semantic_enabled=False,
        enable_blocked_tools=False, headroom_enabled=False,
        mcp_config_path=tmp_path / "missing-mcp.json",
        google_credentials_path=tmp_path / "credentials.json", google_token_path=tmp_path / "token.json")
    vault = ObsidianVault(settings.obsidian_vault_path)
    core = _build_jarvis_core(settings, vault)
    payloads = []
    def handler(request):
        if request.url.path == "/api/show":
            return httpx.Response(200, json={"capabilities": ["tools"]})
        payloads.append(json.loads(request.content))
        return httpx.Response(200, json={"message": {"content": "42"}, "done": True})
    local = core.provider._providers["ollama"]
    local._transport = httpx.MockTransport(handler)
    # A conservative test counter avoids depending on the operator's model cache.
    local._token_count = lambda value: len(json.dumps(value, ensure_ascii=False)) // 2
    assert await core.think("Calcula 19 + 23 y responde el resultado.") == "42"
    assert core.last_experience_id is not None
    assert len(core.tools) > 20
    assert len(payloads[-1].get("tools", [])) <= 4
    assert payloads[-1]["messages"][0]["role"] == "system"
    assert local.last_metrics["estimated_input_tokens"] + 512 <= 8192
    await core.close()
