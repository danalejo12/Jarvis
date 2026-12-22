from __future__ import annotations

from pathlib import Path
from typing import Callable

from app.agent.runtime import AgentRuntime
from app.agent.store import TaskStore
from app.agents.base import BaseAgent
from app.agents.coding import CodingAgent
from app.agents.engine import RuntimeAgent
from app.agents.manager import AgentManager
from app.agents.registry import AgentRegistry
from app.agents.research import ResearchAgent
from app.agents.specs import AGENT_SPECS
from app.ai.context import ConversationContext
from app.ai.jarvis_core import MAX_TOOL_ITERATIONS, JarvisCore
from app.application.events import EventBus
from app.interfaces.llm_provider import LLMProvider
from app.interfaces.tool import Tool
from app.security.permissions import PermissionManager

# Directorio (relativo a `database_path`) donde cada agente guarda sus
# `Task` persistentes. Se crea bajo demanda en el primer `TaskStore.save`.
_TASK_STORE_DIR = "agente_tareas"


def build_runtime_factory(
    provider: LLMProvider,
    database_path: Path,
    tools: dict[str, Tool],
    permission_manager: PermissionManager | None = None,
    *,
    task_timeout_seconds: float = 300.0,
    max_tool_iterations: int = MAX_TOOL_ITERATIONS,
) -> Callable[[BaseAgent], AgentRuntime]:
    """Devuelve el `runtime_factory` que PHASE 1 necesita los `RuntimeAgent`:
    construye (bajo demanda, no al registrar) un `AgentRuntime` cuyo
    `core_factory` arma un `JarvisCore` AISLADO limitado a
    `agent.permitted_tools(tools)`.

    Cada ejecución corre sobre un core fresco (mismo patrón que
    `_automation_core_factory` en `main.py`); el `EventBus` y el
    `TaskStore` son por-agente, no compartidos con la sesión interactiva.
    """

    def _factory(agent: BaseAgent) -> AgentRuntime:
        direccion = database_path.parent / _TASK_STORE_DIR
        context = ConversationContext(database_path)

        def _core_factory() -> JarvisCore:
            tools_del_agente = agent.permitted_tools(tools)
            return JarvisCore(
                provider,
                context,
                tools=tools_del_agente,
                permission_manager=permission_manager,
                max_tool_iterations=max_tool_iterations,
            )

        return AgentRuntime(
            _core_factory,
            EventBus(),
            TaskStore(direccion),
            task_timeout_seconds=task_timeout_seconds,
            llm=provider,
        )

    return _factory


def build_agent_manager(
    provider: LLMProvider,
    database_path: Path,
    tools: dict[str, Tool],
    permission_manager: PermissionManager | None = None,
    *,
    task_timeout_seconds: float = 300.0,
    max_tool_iterations: int = MAX_TOOL_ITERATIONS,
) -> AgentManager:
    """Registro completo de agentes (PHASE 2): `coding` y `research` con sus
    clases especializadas (tools extendidas con opencode/git/tests y
    búsqueda web); `files` y `system` quedan como `RuntimeAgent` genéricos
    con su `AgentSpec` original. Devuelve un `AgentManager` listo para
    delegar."""

    factory = build_runtime_factory(
        provider,
        database_path,
        tools,
        permission_manager,
        task_timeout_seconds=task_timeout_seconds,
        max_tool_iterations=max_tool_iterations,
    )
    registry = AgentRegistry()
    registry.register(CodingAgent(factory))
    registry.register(ResearchAgent(factory))
    for agent_id in ("files", "system"):
        spec = AGENT_SPECS[agent_id]
        registry.register(
            RuntimeAgent(
                spec,
                runtime_factory=factory,
                capabilities=frozenset({agent_id}),
            )
        )
    return AgentManager(registry, default_timeout_seconds=task_timeout_seconds)