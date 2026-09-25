"""Puente con WhatsApp real (Etapa 3 — Second Brain 5.0).

El servicio Node (`whatsapp/bridge.js`, con @whiskeysockets/baileys) levanta
una sesión de WhatsApp Web propia; JARVIS habla con ese proceso por HTTP
local (127.0.0.1). Todo degradable: si node, el paquete o `bridge.js` no
están, las tools informan exactamente qué falta y el resto de JARVIS sigue
funcionando igual.
"""
from __future__ import annotations

from app.whatsapp.client import WhatsAppBridgeClient, WhatsAppBridgeError
from app.whatsapp.service import BridgeStartResult, WhatsAppBridgeService
from app.whatsapp.tools import (
    WhatsAppMessagesTool,
    WhatsAppQrTool,
    WhatsAppSendMessageTool,
    WhatsAppStatusTool,
    build_whatsapp_tools,
)

__all__ = [
    "BridgeStartResult",
    "WhatsAppBridgeClient",
    "WhatsAppBridgeError",
    "WhatsAppBridgeService",
    "WhatsAppMessagesTool",
    "WhatsAppQrTool",
    "WhatsAppSendMessageTool",
    "WhatsAppStatusTool",
    "build_whatsapp_tools",
]