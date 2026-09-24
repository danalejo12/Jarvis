from __future__ import annotations

from typing import Any

from jinja2 import StrictUndefined, TemplateError, Undefined
from jinja2.sandbox import SandboxedEnvironment

# Sandbox de Jinja2 (pallets/jinja, BSD): los workflows los puede escribir el
# LLM, así que una plantilla no debe poder llegar a atributos internos de
# Python (`__class__`, `__globals__`...). StrictUndefined: una variable mal
# escrita falla con un error claro en vez de renderizar vacío en silencio.
_ENV = SandboxedEnvironment(undefined=StrictUndefined, autoescape=False)


class TemplateRenderError(ValueError):
    pass


def render(value: Any, context: dict[str, Any]) -> Any:
    """Renderiza recursivamente strings dentro de dicts/listas. Si un string
    es exactamente una sola expresión (`"{{ pasos.x.output }}"`), devuelve el
    valor con su tipo original (lista, número...) en vez de su texto, así un
    paso puede pasarle una lista entera a una tool."""
    if isinstance(value, str):
        return _render_string(value, context)
    if isinstance(value, dict):
        return {k: render(v, context) for k, v in value.items()}
    if isinstance(value, list):
        return [render(v, context) for v in value]
    return value


def evaluate(expression: str, context: dict[str, Any]) -> bool:
    """Evalúa una condición (`si:`) como expresión Jinja2. Acepta también
    la forma con llaves (`"{{ x }}"`) por comodidad."""
    expr = expression.strip()
    if expr.startswith("{{") and expr.endswith("}}"):
        expr = expr[2:-2].strip()
    try:
        return bool(_ENV.compile_expression(expr, undefined_to_none=False)(**context))
    except TemplateError as exc:
        raise TemplateRenderError(f"Condición inválida '{expression}': {exc}") from exc


def _render_string(text: str, context: dict[str, Any]) -> Any:
    try:
        stripped = text.strip()
        if (
            stripped.startswith("{{")
            and stripped.endswith("}}")
            and stripped.count("{{") == 1
            and "{%" not in stripped
        ):
            resultado = _ENV.compile_expression(stripped[2:-2].strip(), undefined_to_none=False)(**context)
            if isinstance(resultado, Undefined):
                # Devolver el objeto Undefined no dispara el error de
                # StrictUndefined; hay que forzarlo acá.
                resultado._fail_with_undefined_error()
            return resultado
        return _ENV.from_string(text).render(**context)
    except TemplateError as exc:
        raise TemplateRenderError(f"Plantilla inválida '{text}': {exc}") from exc
