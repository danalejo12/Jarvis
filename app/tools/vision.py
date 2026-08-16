from __future__ import annotations

from typing import Any

from app.interfaces.llm_provider import LLMProvider, Message
from app.interfaces.tool import RiskLevel, Tool, ToolResult
from app.interfaces.vision_provider import VisionProvider
from app.security.secrets import SecretScanner


class ScreenAnalysisTool(Tool):
    """Le da a JARVIS "ojos": captura la pantalla actual y la manda a un
    modelo con visión para que la describa/responda sobre ella — no hace
    falta que el usuario adjunte nada.

    `vision_provider` recibe el mismo `LLMProvider` (en la práctica, el
    `ModelRouter` de la Fase 10) que ya usa el `JarvisCore` que la
    construye — no un cliente de API aparte. El `ModelRouter` detecta que
    el mensaje trae una imagen (`Message.images`) y prioriza un proveedor
    con `vision=True` registrado (ver `app/ai/routing/capabilities.py`).
    """

    name = "analizar_pantalla"
    description = (
        "Toma una captura de la pantalla actual y la analiza con un modelo de "
        "IA con visión. Úsala cuando el usuario pregunte qué hay en pantalla, "
        "pida leer texto de una ventana o identificar algo visual — no hace "
        "falta que el usuario adjunte nada, JARVIS mira la pantalla directamente."
    )
    risk_level = RiskLevel.MEDIUM
    input_schema = {
        "type": "object",
        "properties": {
            "pregunta": {
                "type": "string",
                "description": "Qué buscar, leer o preguntar sobre lo que se ve en la pantalla.",
            }
        },
        "required": ["pregunta"],
    }

    def __init__(
        self,
        screen_capture: VisionProvider,
        vision_provider: LLMProvider,
        scanner: SecretScanner | None = None,
    ) -> None:
        self._screen_capture = screen_capture
        self._vision_provider = vision_provider
        self._scanner = scanner or SecretScanner()

    def confirmation_details(self, parameters: dict[str, Any]) -> str:
        return (
            f"Pregunta: {parameters.get('pregunta', '')}\n"
            "Se va a capturar la pantalla completa y enviarla a un proveedor de IA."
        )

    async def execute(self, **kwargs: Any) -> ToolResult:
        pregunta = kwargs["pregunta"]

        try:
            imagen = await self._screen_capture.capture_screen()
        except Exception as exc:  # noqa: BLE001 — se reporta como fallo de la tool, no se oculta
            return ToolResult(success=False, error=f"No se pudo capturar la pantalla: {exc}")

        mensaje = Message(role="user", content=pregunta, images=[imagen])
        try:
            respuesta = await self._vision_provider.generate([mensaje])
        except Exception as exc:  # noqa: BLE001
            return ToolResult(success=False, error=f"Error analizando la pantalla: {exc}")

        texto = respuesta.content
        if self._scanner.contains_secret(texto):
            return ToolResult(
                success=False,
                error=(
                    "El análisis de la pantalla detectó información potencialmente "
                    "sensible y no se muestra."
                ),
            )
        return ToolResult(success=True, output=texto)
