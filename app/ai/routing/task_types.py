from __future__ import annotations

from enum import Enum

from app.interfaces.llm_provider import Message


class TaskType(str, Enum):
    GENERAL = "general"
    CODING = "coding"
    REASONING = "reasoning"
    VISION = "vision"
    TOOL_USE = "tool_use"
    AGENTIC = "agentic"
    FAST_RESPONSE = "fast_response"
    LONG_CONTEXT = "long_context"
    SUMMARIZATION = "summarization"


_CODING_KEYWORDS = (
    "código", "codigo", "bug", "función", "funcion", "script", "python",
    "javascript", "typescript", "clase ", "variable", "compilar", "debug",
    "refactor", "excepción", "excepcion", "traceback", "code", "programa",
    "programar",
)
_REASONING_KEYWORDS = (
    "por qué", "por que", "analizá", "analiza", "compará", "compara",
    "ventajas y desventajas", "razoná", "razona", "paso a paso", "demostrá",
    "demuestra", "explica el razonamiento",
)
_SUMMARIZATION_KEYWORDS = (
    "resumí", "resumi", "resume", "resumen", "en pocas palabras", "sintetizá",
    "sintetiza",
)
_AGENTIC_KEYWORDS = (
    "creá una automat", "crea una automat", "automatización", "automatizacion",
    "delegá", "delega", "agente especializado", "todos los días", "cada",
)

_LONG_CONTEXT_CHAR_THRESHOLD = 4000
_FAST_RESPONSE_CHAR_THRESHOLD = 20


def classify_task(user_input: str, *, tools_available: bool = False, has_image: bool = False) -> TaskType:
    """Clasificación heurística por palabras clave — determinística, sin
    latencia ni costo extra. No se le pregunta a un LLM qué tipo de tarea
    es: eso implicaría una llamada adicional a un proveedor en cada turno,
    justo lo que se busca evitar (ver `app/ai/routing/router.py` y la
    sección 10.10 del diseño de esta fase). Es una heurística simple, no un
    clasificador entrenado — no pretende más precisión de la que tiene.
    """
    if has_image:
        return TaskType.VISION

    texto = user_input.lower()

    if any(k in texto for k in _CODING_KEYWORDS):
        return TaskType.CODING
    if any(k in texto for k in _REASONING_KEYWORDS):
        return TaskType.REASONING
    if any(k in texto for k in _SUMMARIZATION_KEYWORDS):
        return TaskType.SUMMARIZATION
    if any(k in texto for k in _AGENTIC_KEYWORDS):
        return TaskType.AGENTIC

    if len(user_input) > _LONG_CONTEXT_CHAR_THRESHOLD:
        return TaskType.LONG_CONTEXT
    if len(user_input) <= _FAST_RESPONSE_CHAR_THRESHOLD:
        return TaskType.FAST_RESPONSE
    if tools_available:
        return TaskType.TOOL_USE
    return TaskType.GENERAL


def classify_task_from_messages(messages: list[Message], *, tools_available: bool = False) -> TaskType:
    """Busca el último mensaje de usuario (no un `tool_results`) y lo
    clasifica — es lo que ve `ModelRouter` antes de cada llamada a un
    proveedor. Si ese mensaje trae imágenes (Fase 11), la tarea es VISION
    sin importar el texto — es una señal mucho más confiable que buscar
    palabras clave de visión (que ni siquiera existen en `_CODING_KEYWORDS`
    y compañía: no tiene sentido adivinar por texto algo que ya se sabe con
    certeza por la presencia real de una imagen)."""
    for message in reversed(messages):
        if message.role == "user" and not message.tool_results:
            if message.images:
                return TaskType.VISION
            if message.content:
                return classify_task(message.content, tools_available=tools_available)
    return TaskType.GENERAL
