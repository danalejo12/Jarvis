from __future__ import annotations

import asyncio
import sys


class CameraUnavailableError(Exception):
    """La cámara no se pudo usar. El mensaje siempre dice por qué — falta
    OpenCV, no hay cámara conectada o no entregó imagen — para que la tool
    lo reporte tal cual en vez de fallar oscuro."""


class CameraCapture:
    """Toma una foto de la webcam como PNG usando OpenCV (`opencv-python`,
    extra opcional `vision`). La cámara se abre solo durante la captura y se
    libera enseguida: nunca queda encendida entre llamadas.

    PNG y no JPEG porque los providers ya declaran `image/png` para
    `Message.images` (ver `app/ai/providers/`), igual que `ScreenCapture`.
    """

    # Los primeros frames de muchas webcams salen negros o sobreexpuestos
    # mientras se ajusta la exposición automática; se descartan.
    _WARMUP_FRAMES = 5

    def __init__(self, device_index: int = 0) -> None:
        self._device_index = device_index

    async def capture_frame(self) -> bytes:
        return await asyncio.to_thread(self._capture_sync)

    def _capture_sync(self) -> bytes:
        try:
            import cv2
        except ImportError as exc:
            raise CameraUnavailableError(
                "Falta OpenCV para usar la cámara. Instalalo con: pip install -e \".[vision]\""
            ) from exc

        # DirectShow suele abrir antes que MSMF, pero en algunos equipos no
        # expone cámaras integradas o virtuales. Si falla, CAP_ANY permite a
        # OpenCV usar el backend que Windows tenga disponible. Cada intento
        # se libera antes del siguiente para no retener el dispositivo.
        backends = [cv2.CAP_ANY]
        if sys.platform == "win32":
            backends.insert(0, cv2.CAP_DSHOW)

        opened_without_frame = False
        for backend in dict.fromkeys(backends):
            camara = cv2.VideoCapture(self._device_index, backend)
            try:
                if not camara.isOpened():
                    continue
                frame = None
                for _ in range(self._WARMUP_FRAMES):
                    ok, frame = camara.read()
                if not ok or frame is None:
                    opened_without_frame = True
                    continue
                ok, png = cv2.imencode(".png", frame)
                if not ok:
                    raise CameraUnavailableError("No se pudo codificar la imagen de la cámara.")
                return png.tobytes()
            finally:
                camara.release()

        if opened_without_frame:
            raise CameraUnavailableError("La cámara se abrió pero no entregó imagen.")
        raise CameraUnavailableError(
            f"No se pudo abrir la cámara {self._device_index} con los backends disponibles. "
            "¿Está conectada, habilitada en Privacidad de Windows y libre?"
        )
