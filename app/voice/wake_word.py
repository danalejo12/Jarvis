from __future__ import annotations

_STRIP_CHARS = " ,.:;!¿?¡"
_FILLER_WORDS = {"hola", "hey", "oye", "ey", ""}


def extract_command(transcript: str, wake_word: str) -> str | None:
    """Si `transcript` contiene la wake word, devuelve lo que el usuario
    dijo después de ella (puede ser una cadena vacía si solo dijo la wake
    word). Si no la contiene, devuelve `None` — la frase se ignora, no se le
    pide nada a JARVIS (evita que reaccione a cualquier conversación de
    fondo que capture el micrófono en modo escucha continua)."""
    lower = transcript.lower()
    idx = lower.find(wake_word.lower())
    if idx == -1:
        return None
    return transcript[idx + len(wake_word) :].strip(_STRIP_CHARS)


def is_greeting_only(resto: str) -> bool:
    """`True` si lo que sigue a la wake word es solo un saludo (o nada) —
    en ese caso JARVIS debe saludar y escuchar el pedido real a
    continuación, en vez de tratar el saludo como si fuera la instrucción."""
    return resto.lower().strip(_STRIP_CHARS) in _FILLER_WORDS
