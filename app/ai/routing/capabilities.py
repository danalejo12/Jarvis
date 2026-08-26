from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ModelCapability:
    """Capacidades de un proveedor/modelo. Solo se registran capacidades
    confirmadas (empíricamente en este proyecto, o en documentación oficial
    del proveedor) — nunca supuestas. `notes` documenta la base de cada
    valor para que quede auditable de dónde salió cada `True`.
    """

    provider: str
    model: str
    tool_calling: bool
    coding: bool
    reasoning: bool
    vision: bool
    structured_output: bool
    context_window: int | None  # None = no confirmado, no se inventa un número
    cost_status: str  # "free" | "paid" | "unknown"
    notes: str = ""


# Solo capacidades confirmadas — ver docs/NVIDIA_EVALUATION.md para el caso
# de NVIDIA, y el historial del proyecto (docs/ROADMAP.md, Fases 2 y 9) para
# los demás: tool_calling en Google/Groq/OpenRouter viene de uso real y
# repetido dentro de JARVIS, no de una suposición sobre el proveedor.
CAPABILITY_REGISTRY: dict[str, ModelCapability] = {
    "google": ModelCapability(
        provider="google",
        model="gemini-flash-lite-latest",
        tool_calling=True,
        coding=True,
        reasoning=False,
        vision=True,
        structured_output=False,
        context_window=None,
        cost_status="free",
        notes=(
            "tool_calling verificado en vivo repetidamente durante este proyecto "
            "(incluida la corrección del bug de historial de la Fase 9.5). vision: "
            "capacidad nativa bien documentada de la familia Gemini, no verificada "
            "específicamente en este proyecto. structured_output y context_window: "
            "no verificados, se dejan en su valor conservador (False/None) en vez "
            "de asumir un número."
        ),
    ),
    "groq": ModelCapability(
        provider="groq",
        model="llama-3.3-70b-versatile",
        tool_calling=True,
        coding=True,
        reasoning=False,
        vision=False,
        structured_output=False,
        context_window=None,
        cost_status="free",
        notes=(
            "tool_calling verificado en vivo en la Fase 2 de este proyecto. Groq es "
            "un host de inferencia (no entrena modelos propios) — capacidades "
            "heredadas del modelo Llama subyacente."
        ),
    ),
    "openrouter": ModelCapability(
        provider="openrouter",
        model="openai/gpt-oss-20b:free",
        tool_calling=True,
        coding=True,
        reasoning=False,
        vision=False,
        structured_output=False,
        context_window=None,
        cost_status="free",
        notes=(
            "tool_calling verificado en vivo en la Fase 2. Modelo ':free' de "
            "OpenRouter — sujeto a que OpenRouter lo mantenga disponible (ya hubo "
            "un caso de retiro de un modelo ':free' anterior en este proyecto)."
        ),
    ),
    "nvidia": ModelCapability(
        provider="nvidia",
        model="meta/llama-3.3-70b-instruct",
        tool_calling=True,
        coding=True,
        reasoning=False,
        vision=False,
        structured_output=False,
        context_window=None,
        cost_status="unknown",
        notes=(
            "tool_calling confirmado en documentación oficial de NVIDIA NIM "
            "(docs.nvidia.com/nim/large-language-models/.../function-calling.html) "
            "para la familia Llama 3.3. No verificado con una llamada real (sin "
            "API key disponible al integrar este proveedor). cost_status=unknown: "
            "acceso gratis sin tarjeta confirmado por múltiples fuentes "
            "independientes, pero los límites exactos no están publicados "
            "oficialmente — ver docs/NVIDIA_EVALUATION.md. Por eso queda excluido "
            "de la selección automática cuando AI_COST_MODE=free_only, aunque el "
            "usuario lo puede seguir usando manualmente (LLM_PROVIDER=nvidia)."
        ),
    ),
    "ollama": ModelCapability(
        provider="ollama",
        model="mistral:latest",
        tool_calling=False,
        coding=True,
        reasoning=False,
        vision=False,
        structured_output=False,
        context_window=32_768,
        cost_status="free",
        notes=(
            "Fase 12 (Offline). context_window=32768 confirmado en vivo vía "
            "`GET /api/tags` de Ollama (campo context_length del modelo "
            "instalado). tool_calling=False: aunque ese mismo endpoint reporta "
            "'tools' en las capabilities del modelo, una prueba real de tool "
            "calling (POST /v1/chat/completions con `tools`) NO produjo un "
            "tool_calls estructurado — el modelo alucinó un bloque de texto con "
            "forma de llamada a función en vez de usar el mecanismo real, con "
            "finish_reason='stop'. No se puede confiar en la etiqueta 'tools' "
            "del catálogo sin verificarla — por eso ModelRouter no le manda el "
            "schema de tools a Ollama (ver router.py): mejor una respuesta de "
            "texto limpia que una alucinación con forma de tool call. "
            "cost_status=free: corre 100% local, sin costo de API ni límite de "
            "requests — es exactamente el proveedor pensado para seguir "
            "funcionando sin internet (modo degradado)."
        ),
    ),
    "anthropic": ModelCapability(
        provider="anthropic",
        model="claude-haiku-4-5",
        tool_calling=True,
        coding=True,
        reasoning=True,
        vision=True,
        structured_output=True,
        context_window=200_000,
        cost_status="paid",
        notes=(
            "Capacidades documentadas públicamente por Anthropic; context_window "
            "de 200K es una cifra estable y de larga data para la familia Claude. "
            "cost_status=paid: sin nivel gratuito continuo — excluido "
            "automáticamente cuando AI_COST_MODE=free_only (consistente con la "
            "decisión ya tomada en este proyecto de no usar Anthropic por costo)."
        ),
    ),
    "openai": ModelCapability(
        provider="openai",
        model="gpt-4o-mini",
        tool_calling=True,
        coding=True,
        reasoning=True,
        vision=True,
        structured_output=True,
        context_window=128_000,
        cost_status="paid",
        notes=(
            "tool_calling verificado en vivo al integrar este proveedor: una "
            "llamada real con una tool 'sumar' devolvió un ToolCall estructurado "
            "(sumar(a=2, b=2)), no una alucinación en texto. Resto de "
            "capacidades documentadas públicamente por OpenAI para la familia "
            "gpt-4o (vision y JSON mode/structured outputs nativos desde su "
            "lanzamiento), no verificadas aún con una llamada real de este "
            "proyecto. context_window=128K es la cifra publicada para "
            "gpt-4o-mini. cost_status=paid: sin nivel gratuito continuo — "
            "excluido automáticamente cuando AI_COST_MODE=free_only, igual que "
            "Anthropic; usable manualmente "
            "vía LLM_PROVIDER=openai."
        ),
    ),
}


def get_capability(provider_id: str) -> ModelCapability | None:
    return CAPABILITY_REGISTRY.get(provider_id)
