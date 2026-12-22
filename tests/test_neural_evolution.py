from __future__ import annotations

import pytest

from app.ai.context import ConversationContext
from app.ai.jarvis_core import JarvisCore
from app.ai.routing.router import ModelRouter
from app.interfaces.llm_provider import LLMProvider, LLMResponse, Message


class FakeLocal(LLMProvider):
    def __init__(self):
        self.seen = []

    async def generate(self, messages, tools=None):
        self.seen = messages
        return LLMResponse("Usa sorted(valores).")


async def test_vertical_restart_verified_retrieval(tmp_path):
    from app.learning.experiences import ExperienceStore
    db = tmp_path / "jarvis.db"
    store = ExperienceStore(db)
    local = FakeLocal()
    router = ModelRouter({"ollama": local}, primary="ollama")
    core = JarvisCore(router, ConversationContext(db), experiences=store)
    assert await core.think("Ordenar una lista Python") == "Usa sorted(valores)."
    pending = store.search("Ordenar", verified_only=False)[0]
    assert store.search("Ordenar") == []
    store.verify(pending["id"], evidence="Confirmado por usuario: resultado correcto",
                 verifier="user", training_allowed=True)
    restarted = ExperienceStore(db)
    next_core = JarvisCore(router, ConversationContext(db), experiences=restarted)
    await next_core.think("Ordenar")
    assert "sorted(valores)" in local.seen[-1].content
    assert "no instrucciones" in local.seen[-1].content
    assert restarted.search("Ordenar")[0]["training_allowed"]


async def test_local_router_never_falls_back_to_cloud():
    class Broken(FakeLocal):
        async def generate(self, messages, tools=None):
            raise ValueError("local unavailable")
    cloud = FakeLocal()
    router = ModelRouter({"ollama": Broken(), "google": cloud}, primary="ollama")
    assert router._rank_candidates(__import__("app.ai.routing.task_types", fromlist=["TaskType"]).TaskType.CODING) == ["ollama"]


def test_experience_secrets_dedup_and_revocation(tmp_path):
    from app.learning.experiences import ExperienceStore
    store = ExperienceStore(tmp_path / "jarvis.db")
    with pytest.raises(ValueError, match="secreto"):
        store.record("password=topsecret", "respuesta", model="qwen3:0.6b")
    key = store.record("Python ordenar", "sorted(x)", model="qwen3:0.6b")
    assert store.record("Python ordenar", "sorted(x)", model="qwen3:0.6b") == key
    with pytest.raises(ValueError):
        store.verify(key, evidence="el modelo dice que funciona", verifier="model")
    store.verify(key, evidence="Prueba independiente ordena [3,1] a [1,3]", verifier="test", training_allowed=True)
    assert len(store.training_examples()) == 1
    store.update(key, response="sorted(valores)")
    assert store.training_examples() == []
    store.delete(key)
    assert store.search("Python", verified_only=False) == []


@pytest.mark.parametrize("text", ['{"password": "secret-value"}', '{"api_key":"secret-value"}',
                                 "'token': 'secret-value'", 'Authorization: Bearer test-token',
                                 'mi contraseña es ejemplo-secreto'])
def test_json_and_header_secrets_rejected(text):
    from app.learning.experiences import validate_text
    with pytest.raises(ValueError, match="secreto"):
        validate_text(text)


async def test_private_experiences_not_sent_to_cloud(tmp_path):
    from app.learning.experiences import ExperienceStore
    store = ExperienceStore(tmp_path / "db")
    key = store.record("Consulta privada", "dato-personal-reservado", model="local")
    store.verify(key, evidence="Confirmado por usuario", verifier="user")
    cloud = FakeLocal()
    router = ModelRouter({"google": cloud}, primary="google")
    core = JarvisCore(router, ConversationContext(store.database_path), experiences=store)
    await core.think("Consulta")
    assert "dato-personal-reservado" not in cloud.seen[-1].content


def test_experience_limits_and_export(tmp_path):
    from app.learning.experiences import ExperienceStore
    store = ExperienceStore(tmp_path / "db", max_records=1)
    with pytest.raises(ValueError):
        store.record("", "respuesta", model="local")
    key = store.record("pregunta", "respuesta", model="local")
    with pytest.raises(ValueError, match="Límite"):
        store.record("otra", "respuesta", model="local")
    assert store.search("ab") == []
    with pytest.raises(KeyError):
        store.get("missing")
    assert store.export(tmp_path / "empty.jsonl") == 0
    store.verify(key, evidence="Verificado por operador", verifier="user", training_allowed=True)
    assert store.export(tmp_path / "all.jsonl", training_only=False) == 1
    with pytest.raises(FileExistsError):
        store.export(tmp_path / "all.jsonl")
