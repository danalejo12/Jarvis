from __future__ import annotations

from typing import Callable

from app.agent.runtime import AgentRuntime
from app.agents.engine import RuntimeAgent
from app.agents.specs import AGENT_SPECS, AgentSpec

# Tools de ejecución del CodingAgent (PHASE 2): el trabajador autónomo de
# opencode hace la implementación, git los commits breves y
# `ejecutar_tests` la evidencia de que "terminó" es real. No se agregan
# aquí tools ajenas a la especialidad (nada de gmail/calendar/ventas).
CODING_PERMISOS_EXTRA = frozenset(
    {
        "opencode_iniciar", "opencode_estado", "git", "ejecutar_tests",
        # Probar código y mostrar el resultado (gráfico/página) al usuario.
        "ejecutar_codigo", "mostrar_preview", "detener_preview",
    }
)


def coding_spec() -> AgentSpec:
    """Espec del CodingAgent: la de `AGENT_SPECS["coding"]` pero con el
    contrato de evidencia de PHASE 2 (implementar vía opencode, validar con
    tests) en el system prompt y con las tools de ejecución habilitadas."""
    base = AGENT_SPECS["coding"]
    prompt = base.system_prompt.rstrip() + (
        "\n\nPara scripts, cálculos, gráficos y páginas sencillas usás ejecutar_codigo "
        "y mostrar_preview: ejecutá y verificá el resultado real, no entregues solo un bloque de código. "
        "Devolvé las rutas de los archivos generados, la URL local y la captura. "
        "Para implementar cambios amplios en repositorios usás el trabajador autónomo de código "
        "(opencode_iniciar); hacés commits breves con git y validás cada "
        "cambio con ejecutar_tests. Nunca declares la tarea lista sin que "
        "ejecutar_tests haya pasado: la evidencia es el resultado real del "
        "test, no tu palabra. Nunca hagas commits, pushes ni publicaciones sin autorización."
    )
    return AgentSpec(
        id=base.id,
        name=base.name,
        description=base.description + " Implementa con opencode y valida con tests reales.",
        system_prompt=prompt,
        tool_names=base.tool_names | CODING_PERMISOS_EXTRA,
    )


class CodingAgent(RuntimeAgent):
    """Agente de programación que ejecuta sobre `AgentRuntime` con un
    `JarvisCore` aislado cuyas tools son solo las de su especialidad
    (PHASE 1+2). `runtime_factory` recibe el propio agente para que el core
    use `permitted_tools()`."""

    def __init__(
        self,
        runtime_factory: Callable[[RuntimeAgent], AgentRuntime],
        *,
        model_hint: str | None = "reasoning",
    ) -> None:
        super().__init__(
            coding_spec(),
            runtime_factory=runtime_factory,
            capabilities=frozenset({"coding", "python", "testing", "autonomous"}),
            model_hint=model_hint,
        )
