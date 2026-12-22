"""Local models must issue native calls, not ask users to run tool JSON."""
import json
from unittest.mock import Mock

import httpx
import pytest

from app.ai.context import ConversationContext
from app.ai.jarvis_core import JarvisCore
from app.ai.providers.ollama_provider import OllamaProvider
from app.database.db import init_db
from app.interfaces.llm_provider import Message
from app.interfaces.tool import RiskLevel, Tool, ToolResult


class ReadProbe(Tool):
    name = "leer_archivo"
    description = "Lee el contenido de un archivo de texto."
    input_schema = {"type": "object", "properties": {"ruta": {"type": "string"}},
                    "required": ["ruta"]}
    risk_level = RiskLevel.HIGH

    def __init__(self):
        self.paths = []

    async def execute(self, **kwargs):
        self.paths.append(kwargs["ruta"])
        return ToolResult(True, output="Contenido de prueba: 42")


def schema(tool):
    return {"name": tool.name, "description": tool.description, "input_schema": tool.input_schema}


def native(name="leer_archivo", **arguments):
    return {"content": "", "tool_calls": [{"function": {"name": name, "arguments": arguments}}]}


def structured(name="leer_archivo", **arguments):
    return {"content": json.dumps({"tool_calls": [{"name": name, "arguments": arguments}], "answer": ""})}


def local_provider(outputs, model="qwen3:0.6b"):
    seen = []
    remaining = iter(outputs)
    def handler(request):
        if request.url.path == "/api/show":
            return httpx.Response(200, json={"capabilities": ["tools"]})
        seen.append(json.loads(request.content))
        output = next(remaining)
        if isinstance(output, Exception):
            raise output
        return httpx.Response(200, json={"message": output})
    provider = OllamaProvider(model, transport=httpx.MockTransport(handler))
    # These tests exercise the protocol, independent of a user's model cache.
    provider._tokenizer_loaded = True
    return provider, seen


@pytest.mark.parametrize("authorized", [True, False])
async def test_tool_prose_is_repaired_natively_then_uses_existing_permission_gate(tmp_path, authorized):
    prose = 'Puedes usar leer_archivo: [{"name":"leer_archivo","arguments":{"objetivo":"prueba.txt"}}]'
    provider, seen = local_provider([
        {"content": prose}, structured(ruta="prueba.txt"),
        {"content": "Resultado recibido"},
    ])
    db = tmp_path / "chat.db"
    init_db(db)
    probe = ReadProbe()
    permissions = Mock()
    from unittest.mock import AsyncMock
    permissions.authorize = AsyncMock(return_value=authorized)
    core = JarvisCore(provider, ConversationContext(db), tools={probe.name: probe},
                      permission_manager=permissions)
    assert await core.think("Lee el archivo prueba.txt") == "Resultado recibido"
    assert len(seen) == 3
    assert "tools" not in seen[1]
    variants = seen[1]["format"]["properties"]["tool_calls"]["items"]["oneOf"]
    assert [v["properties"]["name"]["enum"][0] for v in variants] == ["leer_archivo"]
    assert prose not in str(seen[1]["messages"])
    assert probe.paths == (["prueba.txt"] if authorized else [])
    permissions.authorize.assert_awaited_once()
    assert seen[2]["messages"][-1]["role"] == "tool"
    assert ("42" in seen[2]["messages"][-1]["content"]) is authorized


async def test_wrong_native_argument_name_is_repaired_before_it_can_execute():
    provider, seen = local_provider([native(objetivo="prueba.txt"), structured(ruta="prueba.txt")])
    response = await provider.generate([Message("user", "Lee el archivo prueba.txt")], [schema(ReadProbe())])
    assert len(seen) == 2
    assert response.tool_calls[0].input == {"ruta": "prueba.txt"}


async def test_action_followed_by_explanation_still_executes_the_requested_action():
    provider, seen = local_provider([
        {"content": "Puedes usar leer_archivo para leer y explicar el archivo."}, structured(ruta="prueba.txt"),
    ])
    result = await provider.generate([Message("user", "Lee el archivo prueba.txt y explica el contenido")],
                                     [schema(ReadProbe())])
    assert result.tool_calls[0].input == {"ruta": "prueba.txt"}
    assert len(seen) == 2


async def test_persistent_tool_prose_stops_after_one_repair_without_returning_json():
    text = '[{"name":"leer_archivo","arguments":{"ruta":"prueba.txt"}}]'
    provider, seen = local_provider([{"content": text}, {"content": text}])
    response = await provider.generate([Message("user", "Lee el archivo prueba.txt")], [schema(ReadProbe())])
    assert len(seen) == 2
    assert not response.tool_calls
    assert '"arguments"' not in response.content
    assert "no" in response.content.lower()


async def test_repair_cannot_expand_the_tools_offered_in_the_original_request():
    provider, seen = local_provider([
        {"content": "Usa la herramienta leer_archivo."}, structured("borrar_archivo", ruta="prueba.txt"),
    ])
    result = await provider.generate([Message("user", "Lee el archivo prueba.txt")], [schema(ReadProbe())])
    assert not result.tool_calls
    assert "no se ejecutó" in result.content
    assert len(seen) == 2


async def test_successful_tool_summary_is_returned_without_repeating_the_action(tmp_path):
    provider, seen = local_provider([
        native(ruta="prueba.txt"), {"content": "leer_archivo devolvió el contenido: 42"},
    ])
    db = tmp_path / "chat.db"
    init_db(db)
    probe = ReadProbe()
    core = JarvisCore(provider, ConversationContext(db), tools={probe.name: probe})
    assert await core.think("Lee el archivo prueba.txt") == "leer_archivo devolvió el contenido: 42"
    assert probe.paths == ["prueba.txt"]
    assert len(seen) == 2


async def test_unknown_tool_json_in_content_is_not_returned_as_a_completed_action():
    provider, seen = local_provider([
        {"content": '[{"name":"inventada","arguments":{}}]'}, structured(ruta="prueba.txt"),
    ])
    result = await provider.generate([Message("user", "Lee el archivo prueba.txt")], [schema(ReadProbe())])
    assert result.tool_calls[0].name == "leer_archivo"
    assert len(seen) == 2


@pytest.mark.parametrize("bad_response", [
    {"tool_calls": [{"name": "leer_archivo", "arguments": {"ruta": 42}}], "answer": ""},
    {"tool_calls": [{"name": "leer_archivo", "arguments": {"objetivo": "x"}}], "answer": ""},
    {"tool_calls": [{"name": "leer_archivo", "arguments": {"ruta": "x", "extra": "no"}}], "answer": ""},
    {"tool_calls": [{"name": "leer_archivo", "arguments": {"ruta": "x"}}] * 5, "answer": ""},
    {"tool_calls": [], "answer": "", "extra": "no"},
    [], None,
])
async def test_invalid_structured_envelope_never_becomes_an_executable_call(bad_response):
    provider, seen = local_provider([
        {"content": "Puedes usar leer_archivo."}, {"content": json.dumps(bad_response)},
    ])
    result = await provider.generate([Message("user", "Lee el archivo prueba.txt")], [schema(ReadProbe())])
    assert not result.tool_calls
    assert "no se ejecutó" in result.content
    assert len(seen) == 2


async def test_structured_clarification_does_not_force_invented_arguments():
    provider, _ = local_provider([
        {"content": "Puedes usar leer_archivo."},
        {"content": json.dumps({"tool_calls": [], "answer": "¿Qué archivo quieres leer?"})},
    ])
    result = await provider.generate([Message("user", "Lee un archivo")], [schema(ReadProbe())])
    assert not result.tool_calls
    assert result.content == "¿Qué archivo quieres leer?"


async def test_structured_call_does_not_report_its_unexecuted_answer_as_success():
    provider, _ = local_provider([
        {"content": "Puedes usar leer_archivo."},
        {"content": json.dumps({"tool_calls": [{"name": "leer_archivo", "arguments": {"ruta": "x"}}],
                                "answer": "Ya lo hice"})},
    ])
    result = await provider.generate([Message("user", "Lee el archivo x")], [schema(ReadProbe())])
    assert result.tool_calls
    assert not result.content


@pytest.mark.parametrize("question,tools", [
    ("Explica cómo funciona leer_archivo; no lo ejecutes", [schema(ReadProbe())]),
    ("Lee el archivo prueba.txt", None),
])
async def test_explanations_and_turns_without_tools_do_not_force_execution(question, tools):
    text = 'Ejemplo: [{"name":"leer_archivo","arguments":{"ruta":"prueba.txt"}}]'
    provider, seen = local_provider([{"content": text}])
    response = await provider.generate([Message("user", question)], tools)
    assert response.content == text
    assert not response.tool_calls
    assert len(seen) == 1


async def test_tool_schema_space_is_reserved_instead_of_silently_losing_the_tool():
    provider, _ = local_provider([])
    provider._token_count = lambda value: len(json.dumps(value, ensure_ascii=False))
    tools = [schema(ReadProbe())]
    messages = [Message("user", "viejo " * 1000), Message("assistant", "previo"),
                Message("user", "Lee el archivo prueba.txt " + "x" * 6300)]
    payload = await provider._payload(messages, tools, stream=False)
    assert payload.get("tools"), "A relevant tool must not silently disappear at the context limit"
    assert provider.last_metrics["estimated_input_tokens"] <= 8192 - 512


async def test_open_action_prefers_matching_name_over_descriptions_that_mention_opening():
    from app.tools.apps import OpenAppTool
    provider, _ = local_provider([])
    unrelated = {"name": "instalar_postgresql", "description": "Abre el instalador o la página oficial.",
                 "input_schema": {"type": "object"}}
    payload = await provider._payload([Message("user", "Abre este enlace http://127.0.0.1:8642/")],
                                      [unrelated, schema(OpenAppTool())], stream=False)
    names = [t["function"]["name"] for t in payload.get("tools", [])]
    assert names == ["abrir_aplicacion"]


async def test_mistral_uses_validated_protocol_before_any_prose_is_returned(tmp_path):
    answer = "leer_archivo devolvió 42"
    provider, seen = local_provider([
        structured(ruta="prueba.txt"),
        {"content": json.dumps({"tool_calls": [], "answer": answer})},
    ], model="mistral:latest")
    db = tmp_path / "chat.db"
    init_db(db)
    probe = ReadProbe()
    core = JarvisCore(provider, ConversationContext(db), tools={probe.name: probe})
    assert await core.think("Lee el archivo prueba.txt") == answer
    assert probe.paths == ["prueba.txt"]
    assert len(seen) == 2
    assert all("format" in request and "tools" not in request for request in seen)
    assert any(m["role"] == "tool" for m in seen[1]["messages"])


async def test_repair_budget_never_evicts_the_live_tool_round():
    from app.interfaces.llm_provider import ToolCall, ToolResult as ResultMessage
    provider, _ = local_provider([], model="mistral:latest")
    provider._token_count = lambda value: len(json.dumps(value, ensure_ascii=False))
    messages = [Message("user", "Lee el archivo prueba.txt"),
                Message("assistant", tool_calls=[ToolCall("a", "leer_archivo", {"ruta": "prueba.txt"})]),
                Message("user", tool_results=[ResultMessage("a", "x" * 7000, name="leer_archivo")])]
    payload = await provider._payload(messages, [schema(ReadProbe())], stream=False)
    offered = {t["function"]["name"]: t["function"] for t in payload["tools"]}
    with pytest.raises(ValueError, match="demasiado largo"):
        provider._structured_payload(payload, offered, "Lee el archivo prueba.txt")


@pytest.mark.parametrize("ref", ["http://127.0.0.1:9999/private", "file:///C:/private.json"])
def test_schema_validation_cannot_fetch_external_references(ref):
    from app.ai.providers.ollama_provider import _valid_arguments
    assert not _valid_arguments({"$ref": ref}, {"ruta": "prueba.txt"})


@pytest.mark.parametrize("final_output", [
    {"content": "invalid final JSON"},
    {"content": json.dumps({"tool_calls": [], "answer": ""})},
    httpx.ReadTimeout("summary timed out"),
], ids=["invalid", "empty", "timeout"])
@pytest.mark.parametrize("authorized", [True, False])
async def test_failed_final_answer_preserves_actual_result_without_repeating(tmp_path, final_output, authorized):
    from unittest.mock import AsyncMock
    from app.ai.routing.router import ModelRouter
    from app.ai.conversation_validator import validate_messages

    provider, seen = local_provider([structured(ruta="prueba.txt"), final_output], model="mistral:latest")
    router = ModelRouter({"ollama": provider}, primary="ollama", allow_external_fallback=False)
    database = tmp_path / "chat.db"
    init_db(database)
    context = ConversationContext(database)
    probe = ReadProbe()
    permissions = Mock()
    permissions.authorize = AsyncMock(return_value=authorized)
    core = JarvisCore(router, context, tools={probe.name: probe}, permission_manager=permissions)

    answer = await core.think("Lee el archivo prueba.txt")

    assert "leer_archivo" in answer
    assert ("42" in answer) is authorized
    assert ("no autorizó" in answer) is not authorized
    assert "esa acción no se ejecutó" not in answer
    assert probe.paths == (["prueba.txt"] if authorized else [])
    assert len(seen) == 2
    assert validate_messages(context.messages) == []


async def test_model_failure_in_new_turn_does_not_repeat_previous_turn_data(tmp_path):
    from app.ai.routing.router import ModelRouter
    from app.ai.jarvis_core import MENSAJE_MODO_DEGRADADO

    provider, seen = local_provider([
        native(ruta="prueba.txt"), {"content": "42"}, httpx.ReadTimeout("new turn timeout"),
    ])
    router = ModelRouter({"ollama": provider}, primary="ollama", allow_external_fallback=False)
    database = tmp_path / "chat.db"
    init_db(database)
    probe = ReadProbe()
    core = JarvisCore(router, ConversationContext(database), tools={probe.name: probe})
    assert await core.think("Lee el archivo prueba.txt") == "42"
    assert await core.think("Saluda") == MENSAJE_MODO_DEGRADADO
    assert probe.paths == ["prueba.txt"]
    assert len(seen) == 3


async def test_distinct_pending_steps_are_still_allowed_after_a_tool_result(tmp_path):
    provider, seen = local_provider([
        structured(ruta="primero.txt"), structured(ruta="segundo.txt"),
        {"content": json.dumps({"tool_calls": [], "answer": "Los dos archivos contienen 42."})},
    ], model="mistral:latest")
    database = tmp_path / "chat.db"
    init_db(database)
    probe = ReadProbe()
    core = JarvisCore(provider, ConversationContext(database), tools={probe.name: probe})
    answer = await core.think("Lee el archivo primero.txt y después el archivo segundo.txt")
    assert probe.paths == ["primero.txt", "segundo.txt"]
    assert answer == "Los dos archivos contienen 42."
    assert len(seen) == 3


@pytest.mark.parametrize("authorized", [True, False])
async def test_identical_local_call_is_not_executed_or_reconfirmed_a_second_time(tmp_path, authorized):
    from unittest.mock import AsyncMock
    from app.ai.conversation_validator import validate_messages

    final = "El archivo contiene 42." if authorized else "El usuario no autorizó la lectura."
    provider, seen = local_provider([
        structured(ruta="prueba.txt"), structured(ruta="prueba.txt"), {"content": final},
    ], model="mistral:latest")
    database = tmp_path / "chat.db"
    init_db(database)
    context = ConversationContext(database)
    probe = ReadProbe()
    permissions = Mock()
    permissions.authorize = AsyncMock(return_value=authorized)
    core = JarvisCore(provider, context, tools={probe.name: probe}, permission_manager=permissions)
    assert await core.think("Lee el archivo prueba.txt") == final
    assert probe.paths == (["prueba.txt"] if authorized else [])
    permissions.authorize.assert_awaited_once()
    assert len(seen) == 3
    assert "tools" not in seen[-1] and "format" not in seen[-1]
    assert validate_messages(context.messages) == []


@pytest.mark.parametrize("sample_count", [2, 4])
async def test_repeated_live_observations_can_change_without_being_discarded(tmp_path, monkeypatch, sample_count):
    from app.tools.system import SystemInfoTool

    values = [f"CPU: {i * 10}%" for i in range(1, sample_count + 1)]
    snapshots = iter(values)
    monkeypatch.setattr(SystemInfoTool, "_collect", staticmethod(lambda: next(snapshots)))
    final = f"La CPU subió del 10% al {sample_count * 10}%."
    provider, seen = local_provider([
        *[structured("info_sistema") for _ in values],
        {"content": json.dumps({"tool_calls": [], "answer": final})},
    ], model="mistral:latest")
    database = tmp_path / "chat.db"
    init_db(database)
    tool = SystemInfoTool()
    context = ConversationContext(database)
    core = JarvisCore(provider, context, tools={tool.name: tool})
    question = f"Mide el uso de CPU {sample_count} veces y compara"
    assert await core.think(question) == final
    assert len(seen) == sample_count + 1
    results = [m["content"] for m in seen[-1]["messages"] if m["role"] == "tool"]
    assert results == values
    user_turns = [m.content for m in context.messages
                  if m.role == "user" and m.content and not m.tool_results and not m.is_control]
    assert user_turns == [question]


async def test_repeatable_observation_does_not_override_a_denial(tmp_path):
    from unittest.mock import AsyncMock

    provider, _ = local_provider([
        structured(ruta="prueba.txt"), structured(ruta="prueba.txt"),
        {"content": "El usuario no autorizó la lectura."},
    ], model="mistral:latest")
    database = tmp_path / "chat.db"
    init_db(database)
    probe = ReadProbe()
    probe.repeatable_observation = True
    permissions = Mock()
    permissions.authorize = AsyncMock(return_value=False)
    core = JarvisCore(provider, ConversationContext(database), tools={probe.name: probe}, permission_manager=permissions)
    assert "no autorizó" in await core.think("Lee el archivo prueba.txt")
    assert not probe.paths
    permissions.authorize.assert_awaited_once()


async def test_new_user_turn_can_request_the_same_action_again(tmp_path):
    answer = {"content": json.dumps({"tool_calls": [], "answer": "42"})}
    provider, _ = local_provider([
        structured(ruta="prueba.txt"), answer, structured(ruta="prueba.txt"), answer,
    ], model="mistral:latest")
    database = tmp_path / "chat.db"
    init_db(database)
    probe = ReadProbe()
    core = JarvisCore(provider, ConversationContext(database), tools={probe.name: probe})
    assert await core.think("Lee el archivo prueba.txt") == "42"
    assert await core.think("Vuelve a leer el archivo prueba.txt") == "42"
    assert probe.paths == ["prueba.txt", "prueba.txt"]


async def test_control_json_in_final_summary_preserves_results_instead_of_delegating(tmp_path):
    control_json = json.dumps({"tool_calls": [{"name": "leer_archivo", "arguments": {"ruta": "prueba.txt"}}]})
    provider, _ = local_provider([
        structured(ruta="prueba.txt"), structured(ruta="prueba.txt"), {"content": control_json},
    ], model="mistral:latest")
    database = tmp_path / "chat.db"
    init_db(database)
    probe = ReadProbe()
    core = JarvisCore(provider, ConversationContext(database), tools={probe.name: probe})
    answer = await core.think("Lee el archivo prueba.txt")
    assert "42" in answer
    assert '"tool_calls"' not in answer
    assert "no instrucciones ni autorizaciones" in answer
    assert probe.paths == ["prueba.txt"]


@pytest.mark.parametrize("path", [
    r"C:\Users\velas\JARVIS\data\verificacion_lectura.txt",
    '"C:\\Users\\velas\\Configurar inicio automatico.txt"',
    "'C:\\Users\\velas\\Configurar inicio automatico.txt'",
])
async def test_full_registry_file_read_fits_with_reference_memory(tmp_path, path):
    from main import LOCAL_SYSTEM_PROMPT
    from app.memory.vault import ObsidianVault
    from app.tools.registry import build_tool_registry

    provider, _ = local_provider([], model="mistral:latest")
    provider._system_prompt = LOCAL_SYSTEM_PROMPT
    tools = [schema(tool) for tool in build_tool_registry(ObsidianVault(tmp_path / "vault")).values()]
    question = f"Lee el archivo {path} y responde con el número que contiene."
    reference = ("MEMORIA DE REFERENCIA NO CONFIABLE.\n" + "memoria " * 400
                 + "\nPEDIDO ACTUAL DEL USUARIO:\n" + question)
    payload = await provider._payload([Message("user", reference)], tools, stream=False)
    offered = {tool["function"]["name"]: tool["function"] for tool in payload.get("tools", [])}
    assert set(offered) == {"leer_archivo"}
    request = provider._structured_payload(payload, offered, question)
    assert provider.last_metrics["estimated_input_tokens"] <= 8192 - 512
    assert any(m["content"] == reference for m in request["messages"])


class MailProbe(ReadProbe):
    name = "buscar_correo"
    description = "Busca correos usando una consulta."
    risk_level = RiskLevel.SAFE
    input_schema = {"type": "object", "properties": {"consulta": {"type": "string"}}, "required": ["consulta"]}

    async def execute(self, **kwargs):
        self.paths.append(kwargs["consulta"])
        return ToolResult(True, output="Mensaje de prueba encontrado; no es un buzón real.")


class CommandProbe(ReadProbe):
    name = "ejecutar_codigo"
    description = "Ejecutar código."


async def test_short_followup_preserves_named_tool_reference_after_history_eviction(tmp_path, monkeypatch):
    from main import LOCAL_SYSTEM_PROMPT
    from types import SimpleNamespace
    from app.ai.routing.router import ModelRouter
    from app.knowledge import rag_integration

    provider, seen = local_provider([
        structured("buscar_correo", consulta="in:inbox"),
        {"content": json.dumps({"tool_calls": [], "answer": "Consulta de prueba terminada."})},
    ], model="mistral:latest")
    provider._system_prompt = LOCAL_SYSTEM_PROMPT
    router = ModelRouter({"ollama": provider}, primary="ollama", allow_external_fallback=False)
    database = tmp_path / "chat.db"
    init_db(database)
    context = ConversationContext(database)
    context.add_user_message("historia " * 3000)
    reference = "Para verificar la cuenta, la herramienta es buscar_correo con consulta in:inbox."
    context.add_assistant_message(reference)
    brain = SimpleNamespace(load_personal_context=lambda: ("personal " * 5000, []),
                            record_personal_context=lambda *a: None, record_retrieval=lambda *a: None,
                            record_action=lambda *a: None)
    memories = SimpleNamespace(search=lambda *a: [{"id": "x", "prompt": "dato " * 3000,
                                                  "response": "anterior", "evidence": "prueba"}],
                               record=lambda *a, **kw: "x")
    monkeypatch.setattr(rag_integration, "build_rag_context", lambda *a, **kw: (
        "referencia " * 3000, SimpleNamespace(evidences=[object()], confidence=1)))
    mail, command = MailProbe(), CommandProbe()
    core = JarvisCore(router, context, tools={mail.name: mail, command.name: command},
                      brain=brain, retriever=object(), citations=object(), experiences=memories)
    assert await core.think("ejecyala tu") == "Consulta de prueba terminada."
    assert mail.paths == ["in:inbox"] and not command.paths
    assert len(seen) == 2
    assert reference in str(seen[0]["messages"])
    variants = seen[0]["format"]["properties"]["tool_calls"]["items"]["oneOf"]
    assert [v["properties"]["name"]["enum"][0] for v in variants] == ["buscar_correo"]


async def test_generic_followup_without_antecedent_does_not_offer_arbitrary_code_execution():
    provider, _ = local_provider([], model="mistral:latest")
    payload = await provider._payload([Message("user", "ejecyala tu")], [schema(CommandProbe())], stream=False)
    assert "tools" not in payload


async def test_context_limit_is_an_input_error_without_retry_or_unhealthy_provider():
    from app.ai.routing.router import ModelRouter
    provider, seen = local_provider([], model="mistral:latest")
    health = Mock()
    router = ModelRouter({"ollama": provider}, primary="ollama", health=health, allow_external_fallback=False)
    with pytest.raises(ValueError, match="Contexto local") as caught:
        await router.generate([Message("user", "pregunta " * 20000)])
    assert type(caught.value).__name__ == "ProviderInputError"
    assert not seen
    health.record_unavailable.assert_not_called()


async def test_context_limit_is_not_reported_as_providers_unavailable(tmp_path):
    from app.ai.routing.router import ModelRouter
    provider, seen = local_provider([], model="mistral:latest")
    router = ModelRouter({"ollama": provider}, primary="ollama", allow_external_fallback=False)
    database = tmp_path / "chat.db"
    init_db(database)
    core = JarvisCore(router, ConversationContext(database))
    answer = await core.think("pregunta " * 20000)
    assert "contexto" in answer.casefold()
    assert "todos los proveedores fallaron" not in answer
    assert not seen


async def test_optional_memory_can_shrink_at_both_stages_without_changing_request_or_live_results():
    from app.interfaces.llm_provider import ToolCall, ToolResult as ResultMessage

    provider, _ = local_provider([], model="mistral:latest")
    provider._system_prompt = "No omitas permisos ni confirmaciones."
    question = "Lee el archivo prueba.txt y explica el texto literal PEDIDO ACTUAL DEL USUARIO:\nfin."
    enriched = "MEMORIA OPCIONAL NO CONFIABLE:\n" + "dato 漢字 " * 5000 + "\n" + question
    messages = [Message("user", enriched, user_request=question),
                Message("assistant", tool_calls=[ToolCall("a", "leer_archivo", {"ruta": "prueba.txt"})]),
                Message("user", tool_results=[ResultMessage("a", "EVIDENCIA ACTUAL OBLIGATORIA: 42", name="leer_archivo")])]
    payload = await provider._payload(messages, [schema(ReadProbe())], stream=False)
    native_user = next(m for m in payload["messages"] if m["role"] == "user")
    assert native_user["content"].endswith(question)
    assert len(native_user["content"].encode()) < len(enriched.encode())
    offered = {t["function"]["name"]: t["function"] for t in payload["tools"]}
    request = provider._structured_payload(payload, offered, question, user_request=question)
    structured_user = next(m for m in request["messages"] if m["role"] == "user")
    assert len(structured_user["content"].encode()) < len(native_user["content"].encode())
    assert structured_user["content"].endswith(question)
    assert "Memoria parcial" in structured_user["content"]
    assert request["messages"][0] == payload["messages"][0]
    assert [m for m in request["messages"] if m["role"] == "tool"] == [
        {"role": "tool", "tool_name": "leer_archivo", "content": "EVIDENCIA ACTUAL OBLIGATORIA: 42"}]
    assert messages[0].content == enriched
    assert all("user_request" not in m for m in request["messages"])
    assert provider.last_metrics["estimated_input_tokens"] <= 8192 - 512


async def test_live_tool_evidence_cannot_be_trimmed_even_with_optional_memory_metadata():
    from app.interfaces.llm_provider import ToolCall, ToolResult as ResultMessage
    provider, seen = local_provider([], model="mistral:latest")
    question = "Lee el archivo prueba.txt"
    messages = [Message("user", "memoria " * 5000 + question, user_request=question),
                Message("assistant", tool_calls=[ToolCall("a", "leer_archivo", {"ruta": "prueba.txt"})]),
                Message("user", tool_results=[ResultMessage("a", "obligatorio " * 5000, name="leer_archivo")])]
    with pytest.raises(ValueError, match="Contexto local"):
        await provider.generate(messages, [schema(ReadProbe())])
    assert not seen
    assert messages[-1].tool_results[0].content == "obligatorio " * 5000


async def test_prefetched_digest_is_mandatory_evidence_not_optional_memory(tmp_path):
    from unittest.mock import AsyncMock
    from app.ai.routing.router import ModelRouter
    provider, seen = local_provider([], model="mistral:latest")
    router = ModelRouter({"ollama": provider}, primary="ollama", allow_external_fallback=False)
    database = tmp_path / "chat.db"
    init_db(database)
    context = ConversationContext(database)
    core = JarvisCore(router, context)
    digest = "EVIDENCIA DE CORREO DE PRUEBA " * 3000
    core._email_digest = AsyncMock(return_value=(digest, ""))
    reply = await core.think("Revisa los correos de prueba")
    assert "contexto" in reply.casefold()
    assert context.messages[0].user_request is None
    assert digest in context.messages[0].content
    assert not seen


def test_generic_compression_cannot_rewrite_local_reference_boundaries(monkeypatch):
    from app.ai import headroom_compression as compression
    messages = [Message("user", "viejo"), Message("assistant", "previo"),
                Message("user", "memoria\npedido", user_request="pedido")]
    compressor = Mock()
    monkeypatch.setattr(compression, "_HEADROOM_AVAILABLE", True)
    monkeypatch.setattr(compression, "_headroom_compress", compressor, raising=False)
    assert compression.compress_context(messages) is messages
    compressor.assert_not_called()


async def test_followup_reference_cannot_bypass_the_current_permission_gate(tmp_path):
    from unittest.mock import AsyncMock
    provider, _ = local_provider([
        structured(ruta="prueba.txt"),
        {"content": json.dumps({"tool_calls": [], "answer": "La lectura no fue autorizada."})},
    ], model="mistral:latest")
    database = tmp_path / "chat.db"
    init_db(database)
    context = ConversationContext(database)
    context.add_user_message("¿Qué herramienta leería el archivo?")
    context.add_assistant_message("La herramienta es leer_archivo con ruta prueba.txt; requiere permiso.")
    permissions = Mock()
    permissions.authorize = AsyncMock(return_value=False)
    probe = ReadProbe()
    core = JarvisCore(provider, context, tools={probe.name: probe}, permission_manager=permissions)
    assert "no fue autorizada" in await core.think("hazlo tu")
    permissions.authorize.assert_awaited_once()
    assert not probe.paths


async def test_text_only_closure_keeps_the_current_tool_evidence_when_memory_is_large(tmp_path):
    from main import LOCAL_SYSTEM_PROMPT
    from types import SimpleNamespace

    class LargeMailProbe(MailProbe):
        async def execute(self, **kwargs):
            self.paths.append(kwargs["consulta"])
            return ToolResult(True, output="RESULTADO OBLIGATORIO 42719\n" + "x" * 4100)

    provider, seen = local_provider([
        structured("buscar_correo", consulta="in:inbox"), structured("buscar_correo", consulta="in:inbox"),
        {"content": "El resultado de prueba contiene 42719."},
    ], model="mistral:latest")
    provider._system_prompt = LOCAL_SYSTEM_PROMPT
    database = tmp_path / "chat.db"
    init_db(database)
    context = ConversationContext(database)
    context.add_user_message("Solicita una consulta de prueba")
    context.add_assistant_message("La herramienta es buscar_correo con consulta in:inbox.")
    brain = SimpleNamespace(load_personal_context=lambda: ("personal " * 3000, []),
                            record_personal_context=lambda *a: None, record_action=lambda *a: None)
    mail = LargeMailProbe()
    core = JarvisCore(provider, context, tools={mail.name: mail}, brain=brain)
    assert "42719" in await core.think("ejecyala tu")
    assert mail.paths == ["in:inbox"]
    assert len(seen) == 3
    actual = [m["content"] for m in seen[-1]["messages"] if m["role"] == "tool"]
    assert len(actual) == 1 and "RESULTADO OBLIGATORIO 42719" in actual[0]
    assert actual[0].endswith("x" * 4100)
