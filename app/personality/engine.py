"""PersonalityEngine — orquestador de personalidad de JARVIS.

Combina persona + dials para generar las instrucciones de personalidad
que se inyectan en el system prompt. Persiste la configuración en el vault
y permite cambiar de persona o ajustar dials en caliente.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from app.core.logging_setup import get_logger
from app.personality.dials import (
    Dial,
    all_dials,
    dials_to_prompt,
    get_dial,
    load_dials,
    save_dials,
)
from app.personality.personas import (
    Persona,
    default_persona,
    get_persona,
    list_personas,
)

log = get_logger("personality.engine")


class PersonalityEngine:
    """Motor de personalidad de JARVIS.

    Mantiene la persona activa y los valores de dials, los persiste en
    el vault, y genera el bloque de texto que se inyecta en el system
    prompt para configurar el estilo de respuesta del LLM.
    """

    def __init__(self, vault_path: Path, persona_name: str = "jarvis") -> None:
        self._vault_path = vault_path
        self._persona = get_persona(persona_name) or default_persona()
        self._dials = load_dials(vault_path)
        log.info(
            "PersonalityEngine: persona=%s, dials=%s",
            self._persona.name,
            {k: f"{v:.1f}" for k, v in self._dials.items()},
        )

    @property
    def persona(self) -> Persona:
        return self._persona

    @property
    def dials(self) -> dict[str, float]:
        return dict(self._dials)

    def set_persona(self, name: str) -> bool:
        """Cambia la persona activa. Retorna False si no existe."""
        persona = get_persona(name)
        if persona is None:
            log.warning("Persona no encontrada: %s", name)
            return False

        self._persona = persona
        # Aplicar defaults de la nueva persona solo para dials que no
        # fueron modificados por el usuario
        for dial_name, default_val in persona.default_dials.items():
            if dial_name not in self._dials:
                self._dials[dial_name] = default_val

        save_dials(self._vault_path, self._dials)
        log.info("Persona cambiada a: %s", name)
        return True

    def set_dial(self, name: str, value: float) -> bool:
        """Ajusta un dial específico. Retorna False si no existe."""
        dial = get_dial(name)
        if dial is None:
            log.warning("Dial no encontrado: %s", name)
            return False

        self._dials[name] = dial.clamp(value)
        save_dials(self._vault_path, self._dials)
        log.info("Dial '%s' ajustado a %.2f", name, self._dials[name])
        return True

    def get_dial_value(self, name: str) -> float | None:
        """Obtiene el valor actual de un dial."""
        return self._dials.get(name)

    def reset_dials(self) -> None:
        """Restablece todos los dials a los defaults de la persona activa."""
        self._dials = {k: v for k, v in self._persona.default_dials.items()}
        save_dials(self._vault_path, self._dials)
        log.info("Dials reseteados a defaults de '%s'", self._persona.name)

    def personality_prompt(self) -> str:
        """Genera el bloque de texto de personalidad para el system prompt.

        Combina las instrucciones de la persona con el estado actual de
        los dials. Retorna string vacío si todo está en default (para no
        gastar tokens innecesariamente).
        """
        parts = []

        # Instrucciones de la persona
        parts.append(f"## Personalidad: {self._persona.label}\n\n{self._persona.instructions}")

        # Dials — siempre se incluyen porque el LLM necesita saber cómo
        # comportarse según los valores actuales
        parts.append(dials_to_prompt(self._dials))

        return "\n\n".join(parts)

    def handle_command(self, text: str) -> str | None:
        """Procesa un comando de personalidad en lenguaje natural.

        Detecta comandos como:
        - "cambia a persona tars"
        - "pone el humor en 0.8"
        - "subí el humor"
        - "bajá la formalidad"
        - "reseteá los dials"
        - "qué persona tenés"

        Retorna la respuesta o None si no es un comando de personalidad.
        """
        text_lower = text.strip().lower()

        # Comando: cambiar persona
        for persona in list_personas():
            if persona.name in text_lower and (
                "persona" in text_lower or "cambi" in text_lower or "modo" in text_lower
            ):
                self.set_persona(persona.name)
                return f"Personalidad cambiada a: {persona.label}. {persona.description}"

        # Comando: resetear dials
        if "reset" in text_lower and ("dial" in text_lower or "personalid" in text_lower):
            self.reset_dials()
            return "Dials reseteados a los valores por defecto de la persona actual."

        # Comando: ver dials actuales
        if ("qué" in text_lower or "que" in text_lower) and (
            "dial" in text_lower or "personalid" in text_lower or "config" in text_lower
        ):
            lines = [f"Persona activa: {self._persona.label}"]
            for d in all_dials():
                val = self._dials.get(d.name, d.default)
                lines.append(f"- {d.label}: {val:.1f}")
            return "\n".join(lines)

        # Comando: ajustar un dial
        for dial in all_dials():
            if dial.name in text_lower:
                # Buscar un número en el texto
                import re
                numbers = re.findall(r"[\d.]+", text_lower)
                if numbers:
                    try:
                        value = float(numbers[0])
                        if self.set_dial(dial.name, value):
                            return f"{dial.label} ajustado a {self._dials[dial.name]:.1f}"
                    except ValueError:
                        pass

                # "subí" / "bajá" → +/- 0.1
                if any(w in text_lower for w in ["subí", "subi", "aumentá", "aumenta", "más", "mas"]):
                    current = self._dials.get(dial.name, dial.default)
                    self.set_dial(dial.name, current + 0.1)
                    return f"{dial.label} ajustado a {self._dials[dial.name]:.1f}"

                if any(w in text_lower for w in ["bajá", "baja", "reducí", "reduci", "menos"]):
                    current = self._dials.get(dial.name, dial.default)
                    self.set_dial(dial.name, current - 0.1)
                    return f"{dial.label} ajustado a {self._dials[dial.name]:.1f}"

        return None
