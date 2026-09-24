from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import StrEnum
from typing import Any


class JarvisState(StrEnum):
    IDLE = "idle"; LISTENING = "listening"; THINKING = "thinking"; EXECUTING_TOOL = "executing_tool"
    VISION = "vision"; SPEAKING = "speaking"; ERROR = "error"; OFFLINE = "offline"
    WAKE_DETECTED = "wake_detected"; INTERRUPTED = "interrupted"


_ALLOWED = {
    # SPEAKING es alcanzable directo desde IDLE (no solo desde THINKING):
    # utterances que no son turnos de conversación (el saludo de la wake
    # word, un resultado de automatización) hablan sin pasar por
    # core.think() — ver ApplicationController.speak_only().
    JarvisState.IDLE: {JarvisState.LISTENING, JarvisState.THINKING, JarvisState.SPEAKING, JarvisState.OFFLINE, JarvisState.WAKE_DETECTED},
    JarvisState.LISTENING: {JarvisState.THINKING, JarvisState.IDLE, JarvisState.ERROR},
    JarvisState.THINKING: {JarvisState.EXECUTING_TOOL, JarvisState.VISION, JarvisState.SPEAKING, JarvisState.IDLE, JarvisState.ERROR},
    JarvisState.EXECUTING_TOOL: {JarvisState.THINKING, JarvisState.IDLE, JarvisState.ERROR},
    JarvisState.VISION: {JarvisState.THINKING, JarvisState.IDLE, JarvisState.ERROR},
    JarvisState.SPEAKING: {JarvisState.IDLE, JarvisState.ERROR, JarvisState.INTERRUPTED, JarvisState.LISTENING},
    # ERROR se comporta como IDLE para cualquier acción nueva del usuario
    # (verificado en vivo): sin esto, un solo error en CUALQUIER turno
    # dejaba la máquina de estados atrapada — el siguiente mensaje/voz
    # intentaba error->thinking o error->listening, ninguna transición
    # válida, y crasheaba TODOS los turnos siguientes hasta reiniciar la
    # app entera. Un error puntual no debe tumbar el resto de la sesión.
    JarvisState.ERROR: {
        JarvisState.IDLE, JarvisState.OFFLINE,
        JarvisState.LISTENING, JarvisState.THINKING, JarvisState.SPEAKING,
    },
    JarvisState.OFFLINE: {JarvisState.IDLE},
    # WAKE_DETECTED: transición temporal mientras se confirma la wake word.
    # Va directo a LISTENING si se confirma, o de vuelta a IDLE si no.
    JarvisState.WAKE_DETECTED: {JarvisState.LISTENING, JarvisState.IDLE, JarvisState.THINKING, JarvisState.SPEAKING},
    # INTERRUPTED: el usuario interrumpió a JARVIS mientras hablaba (barge-in).
    # El TTS se detuvo y se pasa a LISTENING para captar lo que dice.
    JarvisState.INTERRUPTED: {JarvisState.LISTENING, JarvisState.THINKING, JarvisState.IDLE, JarvisState.ERROR},
}


@dataclass(frozen=True)
class JarvisStatus:
    state: JarvisState = JarvisState.IDLE
    metadata: dict[str, Any] = field(default_factory=dict)
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


class StateMachine:
    def __init__(self) -> None:
        self._status = JarvisStatus()

    @property
    def status(self) -> JarvisStatus:
        return self._status

    def transition(self, target: JarvisState, **metadata: Any) -> JarvisStatus:
        # ERROR es la única transición siempre permitida sin importar el
        # estado actual: un error real puede ocurrir en cualquier punto, y
        # negarla acá (en vez de reportar el error de verdad) fue la causa
        # raíz de varios cuelgues reales esta sesión, descubiertos uno por
        # uno como aristas faltantes distintas (executing_tool->speaking,
        # error->thinking, idle->error). En vez de seguir parcheando cada
        # arista, ERROR queda como escape universal.
        if (
            target != self._status.state
            and target != JarvisState.ERROR
            and target not in _ALLOWED[self._status.state]
        ):
            raise ValueError(f"Transicion invalida: {self._status.state} -> {target}")
        self._status = JarvisStatus(target, metadata)
        return self._status
