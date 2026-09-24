from __future__ import annotations

from typing import Any

from app.interfaces.llm_provider import LLMProvider, Message
from app.interfaces.tool import RiskLevel, Tool, ToolResult
from app.interfaces.vision_provider import VisionProvider
from app.security.secrets import SecretScanner
from app.vision.camera import CameraCapture
from app.vision.ocr import LocalOCR
from app.vision.ui_tree import UIInspector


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

    # Punto de extensión: `CameraAnalysisTool` cambia solo de dónde sale la
    # imagen; el análisis y el filtro de secretos son los mismos.
    _source_label = "la pantalla"

    async def _capture(self) -> bytes:
        return await self._screen_capture.capture_screen()

    def confirmation_details(self, parameters: dict[str, Any]) -> str:
        return (
            f"Pregunta: {parameters.get('pregunta', '')}\n"
            "Se va a capturar la pantalla completa y enviarla a un proveedor de IA."
        )

    async def execute(self, **kwargs: Any) -> ToolResult:
        pregunta = kwargs["pregunta"]

        try:
            imagen = await self._capture()
        except Exception as exc:  # noqa: BLE001 — se reporta como fallo de la tool, no se oculta
            return ToolResult(success=False, error=f"No se pudo capturar {self._source_label}: {exc}")

        mensaje = Message(role="user", content=pregunta, images=[imagen])
        try:
            respuesta = await self._vision_provider.generate([mensaje])
        except Exception as exc:  # noqa: BLE001
            return ToolResult(success=False, error=f"Error analizando {self._source_label}: {exc}")

        texto = respuesta.content
        if self._scanner.contains_secret(texto):
            return ToolResult(
                success=False,
                error=(
                    f"El análisis de {self._source_label} detectó información potencialmente "
                    "sensible y no se muestra."
                ),
            )
        return ToolResult(success=True, output=texto)


class CameraAnalysisTool(ScreenAnalysisTool):
    """Igual que `analizar_pantalla` pero con la webcam: toma una foto y la
    manda al mismo modelo con visión. Riesgo HIGH — siempre pide
    confirmación, porque encender la cámara es mucho más invasivo que mirar
    el escritorio. Además solo se registra si `CAMERA_ENABLED=true` (ver
    `main.py`): por defecto JARVIS no tiene acceso a la cámara.
    """

    name = "analizar_camara"
    description = (
        "Toma una foto con la cámara web y la analiza con un modelo de IA con "
        "visión. Úsala cuando el usuario pida que mires algo que te muestra, "
        "qué tiene en la mano, qué hay frente a la cámara o cómo se ve algo."
    )
    risk_level = RiskLevel.HIGH
    input_schema = {
        "type": "object",
        "properties": {
            "pregunta": {
                "type": "string",
                "description": "Qué buscar, leer o preguntar sobre lo que se ve en la cámara.",
            }
        },
        "required": ["pregunta"],
    }
    _source_label = "la cámara"

    def __init__(
        self,
        camera: CameraCapture,
        vision_provider: LLMProvider,
        scanner: SecretScanner | None = None,
    ) -> None:
        self._camera = camera
        self._vision_provider = vision_provider
        self._scanner = scanner or SecretScanner()

    async def _capture(self) -> bytes:
        return await self._camera.capture_frame()

    def confirmation_details(self, parameters: dict[str, Any]) -> str:
        return (
            f"Pregunta: {parameters.get('pregunta', '')}\n"
            "Se va a encender la cámara, tomar una foto y enviarla a un proveedor de IA."
        )


class ReadTextTool(Tool):
    """Lee el texto visible en la pantalla o frente a la cámara con OCR local
    (`LocalOCR`, sobre RapidOCR). A diferencia de `analizar_pantalla`, la
    imagen no sale del equipo: solo el texto extraído vuelve al modelo, y
    pasa antes por el filtro de secretos.

    La fuente `camara` solo existe si se construye con `camera` (es decir,
    con `CAMERA_ENABLED=true`) y eleva el riesgo a HIGH, igual que
    `analizar_camara`.
    """

    name = "leer_texto"
    description = (
        "Lee con OCR local el texto visible en la pantalla o frente a la cámara "
        "y lo devuelve literal. Úsala para transcribir texto exacto (un error, "
        "un código, un documento que el usuario muestra). Para describir o "
        "entender la imagen, usa analizar_pantalla o analizar_camara."
    )
    risk_level = RiskLevel.MEDIUM

    def __init__(
        self,
        screen_capture: VisionProvider,
        ocr: LocalOCR,
        camera: CameraCapture | None = None,
        scanner: SecretScanner | None = None,
    ) -> None:
        self._screen_capture = screen_capture
        self._ocr = ocr
        self._camera = camera
        self._scanner = scanner or SecretScanner()
        fuentes = ["pantalla", "camara"] if camera is not None else ["pantalla"]
        self.input_schema = {
            "type": "object",
            "properties": {
                "fuente": {
                    "type": "string",
                    "enum": fuentes,
                    "description": "De dónde leer el texto. Por defecto, la pantalla.",
                }
            },
        }

    def risk_for(self, parameters: dict[str, Any]) -> RiskLevel:
        if parameters.get("fuente") == "camara":
            return RiskLevel.HIGH
        return self.risk_level

    def confirmation_details(self, parameters: dict[str, Any]) -> str:
        if parameters.get("fuente") == "camara":
            return "Se va a encender la cámara, tomar una foto y leer su texto con OCR local."
        return "Se va a capturar la pantalla completa y leer su texto con OCR local."

    async def execute(self, **kwargs: Any) -> ToolResult:
        fuente = kwargs.get("fuente") or "pantalla"
        if fuente == "camara" and self._camera is None:
            return ToolResult(success=False, error="La cámara está desactivada (CAMERA_ENABLED=false).")

        try:
            if fuente == "camara":
                imagen = await self._camera.capture_frame()
            else:
                imagen = await self._screen_capture.capture_screen()
        except Exception as exc:  # noqa: BLE001
            return ToolResult(success=False, error=f"No se pudo capturar la {fuente}: {exc}")

        try:
            lineas = await self._ocr.read(imagen)
        except Exception as exc:  # noqa: BLE001
            return ToolResult(success=False, error=f"Error leyendo el texto: {exc}")

        if not lineas:
            return ToolResult(success=True, output=f"No se detectó texto en la {fuente}.")
        texto = "\n".join(linea.text for linea in lineas)
        if self._scanner.contains_secret(texto):
            return ToolResult(
                success=False,
                error="El texto leído contiene información potencialmente sensible y no se muestra.",
            )
        return ToolResult(success=True, output=texto)


class ReadUITool(Tool):
    """Lee la estructura de una ventana (botones, campos, menús, textos) vía
    UI Automation (`UIInspector`, sobre pywinauto), con la posición de cada
    control. Solo lectura: no hace clic ni escribe nada. Es la base para que
    un agente sepa dónde actuar sin adivinar por píxeles.

    Riesgo MEDIUM aunque no toca nada: los nombres de los controles son
    contenido de la app (asuntos de correo, chats, datos bancarios). Con
    LOW, un modelo manipulado por prompt injection podría leer cualquier
    ventana sin que el usuario lo vea y sacar el texto por una tool de red
    SAFE; con MEDIUM lo confirma el usuario y, en ejecuciones programadas
    (AutoDeny), se rechaza solo. Mismo nivel que `analizar_pantalla`. El
    filtro de secretos queda como defensa extra, no como control principal.
    """

    name = "leer_interfaz"
    description = (
        "Lee los controles visibles de una ventana de Windows (botones, campos "
        "de texto, menús, pestañas) con su tipo, nombre y coordenadas del "
        "centro. Sin 'titulo', lee la ventana activa. Úsala para saber qué "
        "opciones ofrece una aplicación o dónde está un botón. Las apps web o "
        "Electron exponen pocos controles: para esas, usa leer_texto."
    )
    risk_level = RiskLevel.MEDIUM

    def confirmation_details(self, parameters: dict[str, Any]) -> str:
        return f"Se van a leer los controles y textos de: {parameters.get('titulo') or 'la ventana activa'}"
    input_schema = {
        "type": "object",
        "properties": {
            "titulo": {
                "type": "string",
                "description": "Título completo o parcial de la ventana. Omitir para la ventana activa.",
            }
        },
    }

    def __init__(self, inspector: UIInspector, scanner: SecretScanner | None = None) -> None:
        self._inspector = inspector
        self._scanner = scanner or SecretScanner()

    async def execute(self, **kwargs: Any) -> ToolResult:
        try:
            snapshot = await self._inspector.inspect(kwargs.get("titulo") or None)
        except Exception as exc:  # noqa: BLE001
            return ToolResult(success=False, error=str(exc))

        # Los contenedores sin nombre (Pane, Group...) no le dicen nada al
        # modelo y gastan tokens; se omiten, igual que los de tamaño cero
        # (menús de sistema colapsados: no hay dónde hacer clic).
        lineas = [
            f"{'  ' * (e.depth - 1)}[{e.control_type}] {e.name} @ {e.center}"
            for e in snapshot.elements
            if e.name and e.rect[2] > e.rect[0] and e.rect[3] > e.rect[1]
        ]
        if not lineas:
            return ToolResult(
                success=True,
                output=f"'{snapshot.title}' no expone controles con nombre (probablemente app web/Electron o juego).",
            )
        texto = f"Ventana: {snapshot.title}\n" + "\n".join(lineas)
        if snapshot.truncated:
            texto += "\n(lista recortada: la ventana tiene más controles)"
        if self._scanner.contains_secret(texto):
            return ToolResult(
                success=False,
                error="La interfaz contiene información potencialmente sensible y no se muestra.",
            )
        return ToolResult(success=True, output=texto)
