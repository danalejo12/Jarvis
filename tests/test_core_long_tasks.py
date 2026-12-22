"""JarvisCore en tareas largas: límite configurable, detección de bucles
y cierre con resumen cuando se agotan los pasos."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from app.ai.context import ConversationContext
from app.ai.conversation_validator import sanitize_messages, validate_messages
from app.ai.jarvis_core import MENSAJE_BUCLE, MENSAJE_LIMITE_PASOS, JarvisCore
from app.database.db import init_db
from app.interfaces.llm_provider import LLMProvider, LLMResponse, Message, ToolCall, ToolResult
from app.interfaces.tool import RiskLevel, Tool
from app.interfaces.tool import ToolResult as DomainResult


class _Dummy(Tool):
    name = "paso"
    description = "d"
    risk_level = RiskLevel.SAFE
    input_schema = {"type": "object", "properties": {}}

    async def execute(self, **kwargs: Any) -> DomainResult:
        return DomainResult(success=True, output="ok")


class _ScriptedProvider(LLMProvider):
    """Devuelve `tool_calls` mientras le pasen tools; sin tools, el resumen."""

    def __init__(self, calls: list[ToolCall], summary: str = "resumen final") -> None:
        self._calls = calls
        self._i = 0
        self._summary = summary
        self.calls_without_tools = 0

    async def generate(self, messages: list[Message], tools: list[dict[str, Any]] | None = None) -> LLMResponse:
        if tools is None:
            self.calls_without_tools += 1
            return LLMResponse(content=self._summary)
        call = self._calls[min(self._i, len(self._calls) - 1)]
        self._i += 1
        return LLMResponse(content="", tool_calls=[ToolCall(id=f"c{self._i}", name=call.name, input=call.input)])


@pytest.fixture
def ctx(tmp_path: Path) -> ConversationContext:
    db = tmp_path / "j.db"
    init_db(db)
    return ConversationContext(db)


def _core(provider: LLMProvider, ctx: ConversationContext, limit: int) -> tuple[JarvisCore, list[str]]:
    core = JarvisCore(provider, ctx, tools={"paso": _Dummy()}, max_tool_iterations=limit)
    ejecutadas: list[str] = []

    async def _exec(call: ToolCall) -> ToolResult:
        ejecutadas.append(f"{call.name}:{call.input}")
        return ToolResult(tool_call_id=call.id, content="ok", name=call.name)

    core._execute_tool = _exec  # type: ignore[method-assign]
    return core, ejecutadas


async def test_limit_is_configurable_and_ends_with_summary(ctx: ConversationContext) -> None:
    calls = [ToolCall(id="x", name="paso", input={"n": i}) for i in range(100)]
    provider = _ScriptedProvider(calls, summary="Hice 12 pasos; falta X.")
    core, ejecutadas = _core(provider, ctx, limit=12)

    reply = await core.think("tarea larga")

    assert len(ejecutadas) == 12
    assert reply == "Hice 12 pasos; falta X."
    assert provider.calls_without_tools == 1
    assert any(m.content == MENSAJE_LIMITE_PASOS for m in ctx.messages)
    # El historial sigue siendo válido para el siguiente turno.
    assert validate_messages(sanitize_messages(ctx.messages)) == []


async def test_empty_summary_preserves_completed_results(ctx: ConversationContext) -> None:
    provider = _ScriptedProvider([ToolCall(id="x", name="paso", input={})], summary="")
    core, _ = _core(provider, ctx, limit=2)
    reply = await core.think("tarea")
    assert "paso (resultado)" in reply
    assert "ok" in reply
    assert "no puedo confirmar" in reply


async def test_repeated_identical_call_triggers_loop_warning(ctx: ConversationContext) -> None:
    repetida = ToolCall(id="x", name="leer_archivo", input={"ruta": "a.txt"})
    provider = _ScriptedProvider([repetida])
    core, ejecutadas = _core(provider, ctx, limit=4)

    await core.think("leé a.txt")

    assert len(ejecutadas) == 4
    assert sum(1 for m in ctx.messages if m.content == MENSAJE_BUCLE) == 1
    assert validate_messages(sanitize_messages(ctx.messages)) == []


async def test_different_calls_do_not_trigger_loop_warning(ctx: ConversationContext) -> None:
    calls = [ToolCall(id="x", name="leer_archivo", input={"ruta": f"{i}.txt"}) for i in range(10)]
    core, _ = _core(_ScriptedProvider(calls), ctx, limit=5)
    await core.think("leé todo")
    assert not any(m.content == MENSAJE_BUCLE for m in ctx.messages)


def test_context_trim_keeps_current_question_and_stays_valid(tmp_path: Path) -> None:
    db = tmp_path / "c.db"
    init_db(db)
    ctx = ConversationContext(db, max_messages=10)
    ctx.add_user_message("¿Qué día fue el 20 de julio de 1969?")
    for i in range(20):
        ctx.add_assistant_message("", [ToolCall(id=f"c{i}", name="paso", input={"i": i})])
        ctx.add_tool_results([ToolResult(tool_call_id=f"c{i}", content="ok", name="paso")])

    mensajes = ctx.messages
    assert mensajes[0].content == "¿Qué día fue el 20 de julio de 1969?"
    assert validate_messages(sanitize_messages(mensajes)) == []


async def test_write_file_echoes_real_content_for_self_check(tmp_path: Path) -> None:
    from app.security.file_policy import FileAccessPolicy
    from app.tools.files import WriteFileTool

    tool = WriteFileTool(FileAccessPolicy((tmp_path,)))
    r = await tool.execute(ruta=str(tmp_path / "compras.txt"), contenido="leche\npan\nhuevos")
    assert r.success
    assert "Contenido real del archivo:\nleche\npan\nhuevos" in r.output


def test_brain_registers_vault_in_obsidian_with_backup(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import json
    import os

    from app.memory.brain import ObsidianBrain
    from app.memory.vault import ObsidianVault

    if os.name != "nt":
        pytest.skip("registro de Obsidian solo en Windows")
    appdata = tmp_path / "appdata"
    config = appdata / "obsidian" / "obsidian.json"
    config.parent.mkdir(parents=True)
    config.write_text(json.dumps({"vaults": {"otro": {"path": str(tmp_path / "otro"), "open": True}}}), encoding="utf-8")
    monkeypatch.setenv("APPDATA", str(appdata))
    vault_dir = tmp_path / "JARVIS_VAULT"
    vault_dir.mkdir()
    brain = ObsidianBrain(ObsidianVault(vault_dir))

    assert brain.registered_in_obsidian() is False
    assert brain.register_in_obsidian() is True
    data = json.loads(config.read_text(encoding="utf-8"))
    assert "otro" in data["vaults"]  # el vault existente del usuario se conserva
    assert any(v["path"] == str(vault_dir.resolve()) for v in data["vaults"].values())
    assert (config.parent / "obsidian.json.bak-jarvis").exists()
    assert brain.register_in_obsidian() is True  # idempotente
    assert "vault=JARVIS_VAULT" in brain.vault_uri
