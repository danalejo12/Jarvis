"""Gestión del proceso Node del bridge de WhatsApp.

`WhatsAppBridgeService` administra el ciclo de vida del subproceso
`node whatsapp/bridge.js` — mismo patrón que `OpenCodeManager` con opencode:
el service nunca escribe en el sistema real (credenciales de WhatsApp,
registro de Windows) y las tools pasan por acá. Todo es lazy: construir el
service es barato; `start()`/`ensure_running()` recién ahí lanzan node.
"""
from __future__ import annotations

import asyncio
import os
import shutil
import subprocess
import secrets
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.whatsapp.client import WhatsAppBridgeClient

_DEFAULT_PORT = 8650
_DEFAULT_HEALTH_TRIES = 10
_DEFAULT_HEALTH_DELAY = 0.25
_SHARED_SERVICES: dict[int, "WhatsAppBridgeService"] = {}
_SHARED_LOCK = threading.Lock()


def get_whatsapp_service(port: int = _DEFAULT_PORT) -> "WhatsAppBridgeService":
    """Chat, workflows and automations share one authenticated local bridge."""
    with _SHARED_LOCK:
        if port not in _SHARED_SERVICES:
            _SHARED_SERVICES[port] = WhatsAppBridgeService(port=port)
        return _SHARED_SERVICES[port]


@dataclass(frozen=True)
class BridgeStartResult:
    """Resultado de intentar (o verificar) que el bridge esté corriendo."""

    success: bool
    running: bool
    message: str


def _find_bridge_dir() -> Path:
    return Path(__file__).resolve().parents[2] / "whatsapp"


def _find_node_bin() -> str:
    return shutil.which("node") or "node"


class WhatsAppBridgeService:
    """Arranca, verifica y detiene el bridge de Node.

    `bridge_dir`/`node_bin`/`client` son inyectables para tests (un
    `bridge.js` falso, un `node` falso o un cliente falso — nunca se toca la
    sesión real de WhatsApp del equipo).
    """

    def __init__(
        self,
        *,
        port: int = _DEFAULT_PORT,
        host: str = "127.0.0.1",
        bridge_dir: Path | None = None,
        node_bin: str | None = None,
        client: WhatsAppBridgeClient | None = None,
        health_tries: int = _DEFAULT_HEALTH_TRIES,
        health_delay: float = _DEFAULT_HEALTH_DELAY,
    ) -> None:
        self._port = port
        self._host = host
        self._bridge_dir = (bridge_dir or _find_bridge_dir()).resolve()
        self._node_bin = node_bin or _find_node_bin()
        self._bridge_token = secrets.token_urlsafe(32)
        self._client = client or WhatsAppBridgeClient(host, port, token=self._bridge_token)
        self._health_tries = max(1, health_tries)
        self._health_delay = health_delay
        self._proc: subprocess.Popen | None = None
        self._lock = asyncio.Lock()

    # --- disponibilidad ------------------------------------------------------

    def bridge_available(self) -> bool:
        """`bridge.js` existe y hay un ejecutable node alcanzable."""
        bridge_ok = (self._bridge_dir / "bridge.js").is_file()
        node_ok = Path(self._node_bin).is_file() or shutil.which(self._node_bin) is not None
        return bridge_ok and node_ok

    def is_running(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    # --- ciclo de vida ---------------------------------------------------------

    async def ensure_running(self) -> BridgeStartResult:
        if self.is_running():
            return BridgeStartResult(
                success=True, running=True, message="El puente de WhatsApp ya está corriendo."
            )
        return await self.start()

    async def start(self) -> BridgeStartResult:
        async with self._lock:
            if self.is_running():
                return BridgeStartResult(
                    success=True, running=True, message="El puente de WhatsApp ya está corriendo."
                )
            if not self.bridge_available():
                return BridgeStartResult(
                    success=False,
                    running=False,
                    message="WHATSAPP_BRIDGE_NOT_AVAILABLE: falta `whatsapp/bridge.js` o node. "
                    "Ejecutá `npm install` dentro de `whatsapp/` y verificá que node esté instalado.",
                )
            env = os.environ.copy()
            env["PORT"] = str(self._port)
            env["AUTH_DIR"] = str(self._bridge_dir / "auth")
            env["WHATSAPP_BRIDGE_TOKEN"] = self._bridge_token
            self._proc = subprocess.Popen(
                [self._node_bin, str(self._bridge_dir / "bridge.js")],
                cwd=str(self._bridge_dir),
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                # En Windows, la consola de node no debe asomarse por pantalla.
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if await self._wait_healthy():
                return BridgeStartResult(
                    success=True,
                    running=True,
                    message=f"Puente de WhatsApp arrancado y respondiendo en {self._host}:{self._port}.",
                )
            await self.stop()
            return BridgeStartResult(
                success=False,
                running=False,
                message="WHATSAPP_BRIDGE_START_FAILED: el proceso de node no respondió al healthcheck. "
                "Revisá qué salió corriendo `node whatsapp/bridge.js` a mano.",
            )

    async def stop(self) -> bool:
        """Detiene el bridge. Devuelve True si había algo corriendo que se detuvo."""
        proc, self._proc = self._proc, None
        if proc is None or proc.poll() is not None:
            return False
        try:
            proc.terminate()
            await asyncio.wait_for(asyncio.to_thread(proc.wait, 5), timeout=6)
        except (OSError, subprocess.TimeoutExpired, asyncio.TimeoutError):
            try:
                proc.kill()
            except OSError:
                pass
        return True

    # --- operaciones (delegan al cliente, con garantía de que el bridge corre) ---

    async def status(self) -> dict[str, Any]:
        return await self._client.status()

    async def send(self, to: str, text: str) -> dict[str, Any]:
        return await self._client.send(to, text)

    async def qr(self) -> dict[str, Any]:
        return await self._client.qr()

    async def messages(self) -> dict[str, Any]:
        return await self._client.messages()

    async def logout(self) -> dict[str, Any]:
        return await self._client.logout()

    async def message_action(self, to: str, identifier: str, action: str, text: str = "") -> dict[str, Any]:
        return await self._client.message_action(to, identifier, action, text)

    async def send_file(self, to: str, data: str, filename: str, mimetype: str, caption: str = "") -> dict[str, Any]:
        return await self._client.send_file(to, data, filename, mimetype, caption)

    # --- privados ------------------------------------------------------------------

    async def _wait_healthy(self) -> bool:
        for _ in range(self._health_tries):
            if await self._client.health():
                return True
            await asyncio.sleep(self._health_delay)
        return False
