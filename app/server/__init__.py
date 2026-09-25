"""Servidor web de JARVIS (Etapa 2 — Second Brain 5.0).

JARVIS puede correr contra el navegador en vez de (o además de) la ventana
de escritorio: `python main.py --server` levanta un servidor aiohttp en
`http://127.0.0.1:<SERVER_PORT>` que sirve el dashboard (cerebro animado,
chat, voz y confirmaciones), mantiene una conexión WebSocket hacia el mismo
`JarvisCore` que usan los modos texto/voz/GUI — no es una reimplementación
paralela, es otro frontend para el mismo cerebro.

Paquete:
- `hub.py`   : `WebHub` (conexiones WebSocket + reenvío de eventos) y
               `BrowserConfirmationProvider` (confirmaciones desde el
               navegador, mismo contrato que `GuiConfirmationProvider`).
- `voice.py` : `WebVoice` — el navegador graba y reproduce el audio; acá
               solo se transcribe (Whisper local) y se sintetiza (Edge TTS).
- `app.py`   : `WebServer` — aplicación aiohttp (WebSocket + endpoints
               HTTP de status/STT/TTS + archivos estáticos del dashboard).
"""

from app.server.app import WebServer
from app.server.hub import BrowserConfirmationProvider, WebHub
from app.server.voice import WebVoice

__all__ = ["BrowserConfirmationProvider", "WebHub", "WebServer", "WebVoice"]