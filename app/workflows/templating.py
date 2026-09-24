from __future__ import annotations

from typing import Any

from jinja2 import StrictUndefined, TemplateError, Undefined
from jinja2.sandbox import SandboxedEnvironment, SecurityError

# Sandbox de Jinja2 (pallets/jinja, BSD): los workflows los puede escribir el
# LLM, así que una plantilla no debe poder llegar a atributos internos de
# Python (`__class__`, `__globals__`...). StrictUndefined: una variable mal
# escrita falla con un error claro en vez de renderizar vacío en silencio.
_MAX_POWER_BITS = 4096
_MAX_REPEAT_CHARS = 100_000
_MAX_RENDER_CHARS = 200_000


class _BoundedSandbox(SandboxedEnvironment):
    """El sandbox de Jinja2 bloquea atributos internos pero no limita la
    aritmética: `{{ 9**9**9 }}` o `{{ 'x' * 10**10 }}` colgarían el event
    loop (GUI, voz y scheduler con él). Se interceptan `**` y `*`."""

    intercepted_binops = frozenset({"**", "*"})

    def call_binop(self, context: Any, operator: str, left: Any, right: Any) -> Any:
        # En Jinja `**` asocia a la izquierda: `a**64**64**64` es
        # ((a**64)**64)**64, y cada paso multiplica el tamaño. Se limita el
        # tamaño del resultado (bits), no solo el exponente.
        if (
            operator == "**"
            and isinstance(left, int)
            and isinstance(right, int)
            and right > 0
            and max(abs(left).bit_length(), 1) * right > _MAX_POWER_BITS
        ):
            raise SecurityError("Potencia demasiado grande en una plantilla.")
        if operator == "*":
            for seq, n in ((left, right), (right, left)):
                if isinstance(seq, (str, list, tuple)) and isinstance(n, int) and len(seq) * n > _MAX_REPEAT_CHARS:
                    raise SecurityError("Repetición demasiado grande en una plantilla.")
        return super().call_binop(context, operator, left, right)


_ENV = _BoundedSandbox(undefined=StrictUndefined, autoescape=False)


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
    # Sin bloques `{% %}`: un workflow no los necesita (las condiciones van
    # en `si:`) y dos `for` anidados sobre range(100000) — el máximo del
    # sandbox — son 10^10 iteraciones sobre el event loop.
    if "{%" in text:
        raise TemplateRenderError(f"Plantilla inválida '{text}': no se permiten bloques {{% %}}.")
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
        renderizado = _ENV.from_string(text).render(**context)
    except TemplateError as exc:
        raise TemplateRenderError(f"Plantilla inválida '{text}': {exc}") from exc
    if len(renderizado) > _MAX_RENDER_CHARS:
        raise TemplateRenderError(f"La plantilla '{text[:60]}' produjo un texto demasiado largo.")
    return renderizado
