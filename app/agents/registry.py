from __future__ import annotations

from typing import Iterable

from app.agents.base import BaseAgent


class AgentRegistry:
    """Registro de agentes disponibles (spec PHASE 1). Los ids son únicos;
    registrar dos veces el mismo id es un error (evita sobreescribir un
    agente silenciosamente). El registro es solo catálogo: la selección y
    ejecución las decide `AgentManager`."""

    def __init__(self) -> None:
        self._agents: dict[str, BaseAgent] = {}

    def register(self, agent: BaseAgent) -> None:
        if agent.agent_id in self._agents:
            raise ValueError(f"Agente ya registrado: '{agent.agent_id}'")
        self._agents[agent.agent_id] = agent

    def get(self, agent_id: str) -> BaseAgent | None:
        return self._agents.get(agent_id)

    def require(self, agent_id: str) -> BaseAgent:
        agent = self._agents.get(agent_id)
        if agent is None:
            raise KeyError(f"Agente no registrado: '{agent_id}'")
        return agent

    def all(self) -> tuple[BaseAgent, ...]:
        return tuple(self._agents.values())

    def names(self) -> list[str]:
        return list(self._agents)

    def by_capability(self, capability: str) -> tuple[BaseAgent, ...]:
        return tuple(a for a in self._agents.values() if capability in a.capabilities)

    def register_many(self, agents: Iterable[BaseAgent]) -> None:
        for agent in agents:
            self.register(agent)

    def __len__(self) -> int:
        return len(self._agents)