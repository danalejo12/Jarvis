from __future__ import annotations

from pathlib import Path
from typing import Any

from app.agents.base import AgentResult, AgentStatus
from app.agents.factory import build_agent_manager
from app.agents.specs import AGENT_SPECS
from app.ai.context import ConversationContext
from app.ai.jarvis_core import JarvisCore
from app.interfaces.llm_provider import LLMProvider
from app.interfaces.tool import RiskLevel, Tool, ToolResult
from app.security.permissions import PermissionManager

# Los agentes de PHASE 2 (implementados sobre `AgentRuntime` con tools
# extendidas) se delegan vía `AgentManager`. El resto (`files`, `system`)
# conserva el recorrido legacy por `JarvisCore.think` — su comportamiento
# observable no cambia.
_AGENTES_MANAGER = frozenset({"coding", "research"})


def _resultado_a_toolresult(result: AgentResult) -> ToolResult:
    """Traduce el resultado del `AgentManager` (evidencia incluida) a la
    forma `{success, output, error}` que el resto de JARVIS espera."""
    evidencia = "\n".join(f"- {e}" for e in result.evidence)
    if result.status is AgentStatus.COMPLETED:
        output = result.output
        if evidencia:
            output = f"{output}\nEvidencia:\n{evidencia}"
        return ToolResult(success=True, output=output)
    return ToolResult(
        success=False,
        error=result.error or f"El agente terminó en estado '{result.status.value}'.",
    )


def _agents_description() -> str:
    return "\n".join(f"- {spec.id} ({spec.name}): {spec.description}" for spec in AGENT_SPECS.values())


class DelegateToAgentTool(Tool):
    """Delega una tarea a un `JarvisCore` aislado, con su propio subconjunto
    de tools (`AgentSpec.tool_names`) y su propio contexto de conversación —
    no comparte ni contamina el chat en curso. Reutiliza el mismo
    `LLMProvider` y `PermissionManager` del agente que delega: las tools que
    pedirían confirmación la siguen pidiendo igual, no hay un atajo de
    permisos por delegar.
    """

    name = "delegar_tarea"
    description = (
        "Delega una tarea a un agente especializado en vez de resolverla vos "
        "mismo con herramientas generales — úsala cuando la tarea encaja "
        "claramente en la especialidad de alguno de estos agentes:\n"
        f"{_agents_description()}\n"
        "El agente delegado no ve el resto de la conversación: describí la "
        "tarea de forma clara y autocontenida. Las tools que requieran "
        "confirmación la van a seguir pidiendo igual que si las usaras vos."
    )
    risk_level = RiskLevel.SAFE
    input_schema = {
        "type": "object",
        "properties": {
            "agente": {
                "type": "string",
                "enum": list(AGENT_SPECS.keys()),
                "description": "Id del agente especializado a usar.",
            },
            "tarea": {
                "type": "string",
                "description": "Descripción clara y autocontenida de la tarea a delegar.",
            },
        },
        "required": ["agente", "tarea"],
    }

    def __init__(
        self,
        provider: LLMProvider,
        database_path: Path,
        tools: dict[str, Tool],
        permission_manager: PermissionManager | None = None,
    ) -> None:
        self._provider = provider
        self._database_path = database_path
        self._tools = tools
        self._permissions = permission_manager

    async def execute(self, **kwargs: Any) -> ToolResult:
        agente = kwargs["agente"]
        tarea = kwargs["tarea"]

        spec = AGENT_SPECS.get(agente)
        if spec is None:
            disponibles = ", ".join(AGENT_SPECS)
            return ToolResult(
                success=False, error=f"Agente desconocido: '{agente}'. Disponibles: {disponibles}"
            )

        if agente in _AGENTES_MANAGER:
            manager = build_agent_manager(
                self._provider, self._database_path, self._tools, self._permissions
            )
            resultado = await manager.execute(agente, tarea)
            return _resultado_a_toolresult(resultado)

        tools_del_agente = {name: tool for name, tool in self._tools.items() if name in spec.tool_names}
        context = ConversationContext(self._database_path)
        sub_core = JarvisCore(
            self._provider, context, tools=tools_del_agente, permission_manager=self._permissions
        )

        respuesta = await sub_core.think(f"{spec.system_prompt}\n\nTarea encomendada por JARVIS: {tarea}")
        return ToolResult(success=True, output=respuesta)
