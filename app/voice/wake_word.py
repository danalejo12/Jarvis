from __future__ import annotations

import re

_STRIP_CHARS = " ,.:;!¿?¡"
_FILLER_WORDS = {"hola", "hey", "oye", "ey", ""}
_MAX_WAKE_WORD_DISTANCE = 2


def _levenshtein(a: str, b: str) -> int:
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, start=1):
        curr = [i] + [0] * len(b)
        for j, cb in enumerate(b, start=1):
            cost = 0 if ca == cb else 1
            curr[j] = min(prev[j] + 1, curr[j - 1] + 1, prev[j - 1] + cost)
        prev = curr
    return prev[-1]


def extract_command(transcript: str, wake_word: str) -> str | None:
    """Si `transcript` contiene la wake word, devuelve lo que el usuario
    dijo después de ella (puede ser una cadena vacía si solo dijo la wake
    word). Si no la contiene, devuelve `None` — la frase se ignora, no se le
    pide nada a JARVIS (evita que reaccione a cualquier conversación de
    fondo que capture el micrófono en modo escucha continua).

    Primero intenta un match exacto de substring (rápido, cubre el caso
    común). Si falla, cae a un match difuso por palabra (Levenshtein <=2)
    porque Whisper transcribe "jarvis" foneticamente mal con frecuencia
    ("yarbis", "jarbis", "harvis") — verificado en vivo: sin esto, decir
    "JARVIS" en voz alta se ignoraba en silencio."""
    wake_word = wake_word.lower().strip()
    lower = transcript.lower()
    idx = lower.find(wake_word)
    if idx != -1:
        return transcript[idx + len(wake_word) :].strip(_STRIP_CHARS)

    for match in re.finditer(r"\S+", transcript):
        word = match.group().strip(_STRIP_CHARS).lower()
        if word and _levenshtein(word, wake_word) <= _MAX_WAKE_WORD_DISTANCE:
            return transcript[match.end() :].strip(_STRIP_CHARS)

    return None


def is_greeting_only(resto: str) -> bool:
    """`True` si lo que sigue a la wake word es solo un saludo (o nada) —
    en ese caso JARVIS debe saludar y escuchar el pedido real a
    continuación, en vez de tratar el saludo como si fuera la instrucción."""
    return resto.lower().strip(_STRIP_CHARS) in _FILLER_WORDS
