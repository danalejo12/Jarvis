from __future__ import annotations

from app.interfaces.llm_provider import Message


class ConversationValidationError(Exception):
    """El historial de conversación quedó en un estado estructuralmente
    inválido (ej. una respuesta de tool sin su llamada correspondiente, o
    viceversa) incluso después de intentar repararlo — no se debe enviar a
    ningún proveedor de LLM tal cual: Gemini (y cualquier proveedor con tool
    calling estricto) rechaza la conversación completa con 400 si la
    secuencia de turnos no es válida.
    """


def sanitize_messages(messages: list[Message]) -> list[Message]:
    """Repara la corrupción que puede introducir el truncamiento del
    historial (`ConversationContext`), en sus dos formas posibles:

    1. Un mensaje de `tool_results` que quedó primero en la lista, sin el
       `tool_calls` que le corresponde (porque ese mensaje anterior ya se
       recortó) — Gemini exige que todo `tool_results` venga inmediatamente
       después de su `tool_calls`.
    2. Un mensaje de `tool_calls` que quedó primero en la lista — aunque su
       propio `tool_results` siga intacto justo después (el par en sí no
       está roto), Gemini igual lo rechaza porque exige que toda llamada a
       una tool venga después de un turno de usuario (o de una respuesta de
       tool anterior), y si es el primer mensaje de la conversación no hay
       nada antes que lo justifique.

    En ambos casos la reparación es la misma: descartar mensajes desde el
    principio de la lista mientras sigan siendo parte de una ronda de tool
    calling (tengan `tool_calls` o `tool_results`), hasta llegar a un
    mensaje "normal" (o vaciar la lista). Esto también resuelve en cascada
    el caso 2: al descartar el `tool_calls` huérfano, su `tool_results` que
    lo seguía queda como nuevo primer mensaje y cae en el caso 1, así que el
    mismo bucle lo descarta también.
    """
    sanitized = list(messages)
    while sanitized and (sanitized[0].tool_calls or sanitized[0].tool_results):
        sanitized = sanitized[1:]
    return sanitized


def validate_messages(messages: list[Message]) -> list[str]:
    """Devuelve la lista de problemas estructurales encontrados en
    `messages` (vacía si la conversación es válida para tool calling). No
    modifica `messages`. Pensado para correr justo antes de llamarlo al
    proveedor, después de `sanitize_messages`.
    """
    problems: list[str] = []

    for index, message in enumerate(messages):
        if not message.content and not message.tool_calls and not message.tool_results and not message.images:
            problems.append(f"Mensaje #{index} ({message.role}) está completamente vacío.")

        if message.tool_calls:
            call_ids = [call.id for call in message.tool_calls]
            if len(call_ids) != len(set(call_ids)):
                problems.append(f"Mensaje #{index}: ids de tool_call duplicados: {call_ids}.")

            # Gemini exige que toda llamada a una tool venga inmediatamente
            # después de un turno de usuario (mensaje normal o tool_results
            # previo — ambos se guardan con role="user" en este modelo) —
            # nunca puede ser el primer mensaje de la conversación ni venir
            # después de otro turno del asistente.
            if index == 0:
                problems.append(f"Mensaje #{index}: llama a una tool pero es el primer mensaje del historial.")
            elif messages[index - 1].role != "user":
                problems.append(
                    f"Mensaje #{index}: llama a una tool pero el mensaje anterior no es de rol 'user' "
                    f"(es '{messages[index - 1].role}')."
                )

            siguiente = messages[index + 1] if index + 1 < len(messages) else None
            if siguiente is None or not siguiente.tool_results:
                nombres = [call.name for call in message.tool_calls]
                problems.append(
                    f"Mensaje #{index}: llama a {nombres} pero no hay un mensaje de "
                    "tool_results inmediatamente después."
                )
            else:
                result_ids = {result.tool_call_id for result in siguiente.tool_results}
                faltantes = [call_id for call_id in call_ids if call_id not in result_ids]
                if faltantes:
                    problems.append(f"Mensaje #{index}: faltan tool_results para los ids {faltantes}.")

        if message.tool_results:
            anterior = messages[index - 1] if index > 0 else None
            if anterior is None or not anterior.tool_calls:
                problems.append(f"Mensaje #{index}: tiene tool_results sin un tool_call inmediatamente antes.")
            else:
                call_ids = {call.id for call in anterior.tool_calls}
                huerfanos = [
                    result.tool_call_id
                    for result in message.tool_results
                    if result.tool_call_id not in call_ids
                ]
                if huerfanos:
                    problems.append(
                        f"Mensaje #{index}: tool_results con ids sin llamada correspondiente: {huerfanos}."
                    )

    return problems
