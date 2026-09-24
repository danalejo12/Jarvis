from __future__ import annotations

from typing import Callable

from app.agent.runtime import AgentRuntime
from app.agents.engine import RuntimeAgent
from app.agents.specs import AGENT_SPECS, AgentSpec

# Tools de investigación del ResearchAgent (PHASE 2): búsqueda web, grabado
# de fuentes (conocimiento) y consulta a la memoria existente. Nada ajeno
# a su especialidad (no recibe tools de ejecución/comandos).
RESEARCH_PERMISOS_EXTRA = frozenset(
    {
        "buscar_web",
        "fetch_url",
        "investigar",
        "consultar_memoria",
        "explorar_grafo",
        "ver_fuentes",
    }
)


def research_spec() -> AgentSpec:
    """Espec del ResearchAgent: la de `AGENT_SPECS["research"]` (memoria de
    notas) extendida con búsqueda web y conocimiento, con el contrato de
    citar fuentes en el system prompt."""
    base = AGENT_SPECS["research"]
    prompt = base.system_prompt.rstrip() + (
        "\n\nConsultá la memoria local primero y completá con búsqueda web "
        "cuando falte contexto. Todo resultado debe listar sus fuentes "
        "(ver_fuentes) — una respuesta sin fuentes no es concluyente."
    )
    return AgentSpec(
        id=base.id,
        name=base.name,
        description=base.description + " Consulta la memoria local y la web, con fuentes citadas.",
        system_prompt=prompt,
        tool_names=base.tool_names | RESEARCH_PERMISOS_EXTRA,
    )


class ResearchAgent(RuntimeAgent):
    """Agente de investigación que ejecuta sobre `AgentRuntime` con un
    `JarvisCore` aislado limitado a notas/memoria/búsqueda web
    (PHASE 1+2)."""

    def __init__(
        self,
        runtime_factory: Callable[[ResearchAgent], AgentRuntime],
        *,
        model_hint: str | None = "reasoning",
    ) -> None:
        super().__init__(
            research_spec(),
            runtime_factory=runtime_factory,
            capabilities=frozenset({"research", "memory", "web", "knowledge"}),
            model_hint=model_hint,
        )