"""OLLAMA_MODEL es la única fuente del modelo local."""
from __future__ import annotations

import os

from app.core.config import DEFAULT_OLLAMA_MODEL, configured_ollama_model
from app.core.local_service_supervisor import local_environment


def test_environment_wins_over_env_file_and_default(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    monkeypatch.delenv("OLLAMA_MODEL", raising=False)
    assert configured_ollama_model(env) == DEFAULT_OLLAMA_MODEL
    env.write_text("OLLAMA_MODEL=qwen3:1.7b\nOPENAI_API_KEY=privada\n", encoding="utf-8")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    assert configured_ollama_model(env) == "qwen3:1.7b"
    assert "OPENAI_API_KEY" not in os.environ
    monkeypatch.setenv("OLLAMA_MODEL", "qwen3:4b")
    assert configured_ollama_model(env) == "qwen3:4b"


def test_supervisor_uses_the_same_model_for_every_service():
    env = local_environment({"OLLAMA_MODEL": "qwen3:4b", "AGENT_MODEL": "otro", "MODEL": "otro"})
    assert env["OLLAMA_MODEL"] == env["AGENT_MODEL"] == env["MODEL"] == "qwen3:4b"
    assert local_environment({})["OLLAMA_MODEL"] == DEFAULT_OLLAMA_MODEL
