from __future__ import annotations

from typing import Any

from app.agents.catalog import SPECIALIST_TOOLS, AgentCatalog
from app.database.db import init_db
from app.interfaces.llm_provider import LLMProvider, LLMResponse, Message
from app.interfaces.tool import RiskLevel, Tool, ToolResult
from app.tools.specialists import ConsultSpecialistTool, SearchSpecialistTool


def _agent(directory, name: str, description: str, body: str = "Eres un experto.") -> None:
    (directory / f"{name}.md").write_text(
        f"---\nname: {name}\ndescription: {description}\n---\n\n# {name}\n\n{body}\n", encoding="utf-8"
    )


def _catalog(tmp_path) -> AgentCatalog:
    d = tmp_path / "agents"
    d.mkdir()
    _agent(d, "seo-specialist", "Technical SEO and organic search growth.")
    _agent(d, "security-architect", "Threat modeling and secure architecture reviews.")
    _agent(d, "financial-analyst", "Financial modeling, forecasting and scenario analysis. " + "x" * 300)
    (d / "roto.md").write_text("sin frontmatter", encoding="utf-8")
    (d / "yaml-malo.md").write_text("---\nname: [x\n---\ncuerpo", encoding="utf-8")
    (d / "lista.md").write_text("---\n- a\n---\ncuerpo", encoding="utf-8")
    (d / "sin-desc.md").write_text("---\nname: sin-desc\n---\ncuerpo", encoding="utf-8")
    (d / "notas.txt").write_text("no es un agente", encoding="utf-8")
    return AgentCatalog(d)


def test_catalog_loads_valid_agents_and_skips_broken_files(tmp_path):
    agentes = _catalog(tmp_path).load()

    assert sorted(agentes) == ["financial-analyst", "security-architect", "seo-specialist"]
    assert agentes["seo-specialist"].prompt.startswith("# seo-specialist")
    assert agentes["seo-specialist"].description == "Technical SEO and organic search growth."


def test_catalog_uses_file_name_when_frontmatter_has_no_name(tmp_path):
    d = tmp_path / "agents"
    d.mkdir()
    (d / "Data-Engineer.md").write_text("---\ndescription: Pipelines.\n---\nCuerpo", encoding="utf-8")

    assert AgentCatalog(d).get("DATA-ENGINEER").description == "Pipelines."


def test_catalog_without_directory_is_empty(tmp_path):
    catalog = AgentCatalog(tmp_path / "no-existe")

    assert catalog.load() == {}
    assert catalog.search("seo") == []


def test_catalog_skips_unreadable_files(tmp_path, monkeypatch):
    catalog = _catalog(tmp_path)
    original = type(tmp_path).read_text

    def _read(self, *args, **kwargs):
        if self.name == "seo-specialist.md":
            raise OSError("bloqueado")
        return original(self, *args, **kwargs)

    monkeypatch.setattr(type(tmp_path), "read_text", _read)

    assert "seo-specialist" not in catalog.load()


def test_search_ranks_id_matches_first_and_ignores_short_or_unrelated_words(tmp_path):
    catalog = _catalog(tmp_path)

    assert [a.id for a in catalog.search("security review")] == ["security-architect"]
    assert [a.id for a in catalog.search("modeling")][:2] == ["financial-analyst", "security-architect"]
    assert catalog.search("a b") == []
    assert catalog.search("cocina") == []
    assert len(catalog.search("growth analysis modeling", limit=1)) == 1


async def test_search_tool_lists_matches_with_short_descriptions(tmp_path):
    tool = SearchSpecialistTool(_catalog(tmp_path))

    resultado = await tool.execute(tema="financial")
    corta = await tool.execute(tema="seo")
    vacio = await tool.execute(tema="cocina")

    assert tool.risk_level == RiskLevel.SAFE
    assert resultado.output.startswith("- financial-analyst: Financial modeling")
    assert resultado.output.endswith("…")
    assert corta.output == "- seo-specialist: Technical SEO and organic search growth."
    assert "Ningún especialista" in vacio.output


class _Provider(LLMProvider):
    def __init__(self) -> None:
        self.messages: list[Message] = []
        self.tools: list[str] = []

    async def generate(self, messages, tools=None) -> LLMResponse:
        self.messages = messages
        self.tools = [t["name"] for t in (tools or [])]
        return LLMResponse(content="Recomiendo mejorar los títulos.")


class _Tool(Tool):
    description = "x"
    risk_level = RiskLevel.SAFE
    input_schema = {"type": "object", "properties": {}}

    def __init__(self, name: str) -> None:
        self.name = name

    async def execute(self, **kwargs: Any) -> ToolResult:
        return ToolResult(success=True, output="ok")


async def test_consult_runs_the_specialist_with_its_prompt_and_read_only_tools(tmp_path):
    db = tmp_path / "jarvis.db"
    init_db(db)
    provider = _Provider()
    tools = {n: _Tool(n) for n in ("buscar_web", "leer_nota", "ejecutar_comando", "enviar_correo")}
    tool = ConsultSpecialistTool(_catalog(tmp_path), provider, db, tools)

    resultado = await tool.execute(especialista="SEO-Specialist", tarea="Revisa mi web")

    assert resultado.success
    assert resultado.output == "[seo-specialist] Recomiendo mejorar los títulos."
    prompt = provider.messages[-1].content
    assert prompt.startswith("# seo-specialist")
    assert "Solo tienes estas herramientas: buscar_web, leer_nota." in prompt
    assert prompt.endswith("Tarea encomendada por JARVIS: Revisa mi web")
    assert sorted(provider.tools) == ["buscar_web", "leer_nota"]
    assert "ejecutar_comando" not in SPECIALIST_TOOLS and "enviar_correo" not in SPECIALIST_TOOLS


async def test_consult_without_allowed_tools_says_so(tmp_path):
    db = tmp_path / "jarvis.db"
    init_db(db)
    provider = _Provider()

    await ConsultSpecialistTool(_catalog(tmp_path), provider, db, {}).execute(especialista="seo-specialist", tarea="x")

    assert "Solo tienes estas herramientas: ninguna." in provider.messages[-1].content


async def test_consult_unknown_specialist_fails_clearly(tmp_path):
    tool = ConsultSpecialistTool(_catalog(tmp_path), _Provider(), tmp_path / "jarvis.db", {})

    resultado = await tool.execute(especialista="chef", tarea="x")

    assert not resultado.success
    assert "buscar_especialista" in resultado.error
