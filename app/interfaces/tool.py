from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import IntEnum
from typing import Any


class RiskLevel(IntEnum):
    """Niveles de riesgo del PermissionManager (Fase 5)."""

    SAFE = 0  # ej. consultar CPU, hora
    LOW = 1  # ej. abrir aplicación
    MEDIUM = 2  # requiere confirmación según configuración
    HIGH = 3  # siempre requiere confirmación (ej. eliminar archivos)
    BLOCKED = 4  # bloqueada por defecto


@dataclass(frozen=True)
class ToolResult:
    success: bool
    output: Any = None
    error: str | None = None


class Tool(ABC):
    """Contrato de una herramienta de JARVIS. Implementado en Fase 4."""

    name: str
    description: str
    risk_level: RiskLevel
    input_schema: dict[str, Any]
    # Live observations can legitimately poll changing state in one turn.
    # One-shot operations and denied calls must not be repeated implicitly.
    repeatable_observation: bool = False

    def risk_for(self, parameters: dict[str, Any]) -> RiskLevel:
        """Permite que una operacion concreta eleve el riesgo de la tool."""
        return self.risk_level

    def confirmation_details(self, parameters: dict[str, Any]) -> str:
        return "\n".join(f"{key}: {value}" for key, value in parameters.items()) or "Sin parametros."

    @abstractmethod
    async def execute(self, **kwargs: Any) -> ToolResult:
        ...
