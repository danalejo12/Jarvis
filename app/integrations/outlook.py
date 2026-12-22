"""Microsoft Graph with public-client OAuth; no passwords or client secrets."""
from __future__ import annotations

import asyncio
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any


class OutlookError(RuntimeError):
    pass


class OutlookClient:
    scopes = "offline_access User.Read Mail.ReadWrite Mail.Send"

    def __init__(self, workspace: Path, client_id: str | None = None) -> None:
        self.client_id = client_id if client_id is not None else os.getenv("OUTLOOK_CLIENT_ID", "")
        self.token_path = workspace / "data" / ".credentials" / "outlook_token.json"
        self._flow: dict[str, Any] | None = None
        self._flow_started = 0.0
        self._last_poll = 0.0
        self._lock = asyncio.Lock()

    def _configured(self) -> None:
        try:
            uuid.UUID(self.client_id)
        except ValueError:
            raise OutlookError("Falta OUTLOOK_CLIENT_ID: registra una aplicación de Microsoft con cuentas personales y flujos de cliente público. No se necesita contraseña ni client secret.") from None

    @staticmethod
    def _http(url: str, method: str = "GET", *, form: dict[str, Any] | None = None,
              body: dict[str, Any] | None = None, token: str = "") -> dict[str, Any]:
        headers = {"Accept": "application/json"}
        data = None
        if form is not None:
            data = urllib.parse.urlencode(form).encode()
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        elif body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        if token:
            headers["Authorization"] = "Bearer " + token
            headers["Prefer"] = 'outlook.body-content-type="text"'
        request = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                raw = response.read(10 * 1024 * 1024)
                return json.loads(raw) if raw else {}
        except urllib.error.HTTPError as exc:
            # Device-code pending/slow_down are expected states. Do not expose tokens.
            if form is not None:
                try:
                    error = json.loads(exc.read()).get("error", "oauth_failed")
                except (ValueError, OSError):
                    error = "oauth_failed"
                return {"error": error}
            raise OutlookError(f"Microsoft Graph rechazó la operación (HTTP {exc.code}). Verifica sesión, permisos e ID.") from None
        except (OSError, ValueError) as exc:
            raise OutlookError(f"No se pudo contactar Microsoft ({type(exc).__name__}).") from None

    async def begin_login(self) -> dict[str, Any]:
        self._configured()
        async with self._lock:
            flow = await asyncio.to_thread(self._http,
                "https://login.microsoftonline.com/consumers/oauth2/v2.0/devicecode", "POST",
                form={"client_id": self.client_id, "scope": self.scopes})
            if "device_code" not in flow:
                raise OutlookError("Microsoft no inició OAuth. Revisa que la aplicación admita cuentas personales y flujos públicos.")
            self._flow = flow
            self._flow_started = time.monotonic()
            self._last_poll = 0
            return {"url": flow["verification_uri"], "codigo": flow["user_code"],
                    "vence_en_segundos": flow["expires_in"],
                    "siguiente_paso": "Inicia sesión en Microsoft y luego usa comprobar_outlook."}

    def _save_token(self, token: dict[str, Any]) -> None:
        token["expires_at"] = time.time() + int(token.get("expires_in", 3600))
        self.token_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.token_path.with_suffix(".tmp")
        temporary.write_text(json.dumps(token), encoding="utf-8")
        os.replace(temporary, self.token_path)

    async def finish_login(self) -> dict[str, Any]:
        self._configured()
        async with self._lock:
            if self._flow is None:
                if self.token_path.exists():
                    return await self._request_locked("GET", "/me", query={"$select": "displayName,mail,userPrincipalName"})
                raise OutlookError("Primero usa vincular_outlook.")
            now = time.monotonic()
            if now - self._flow_started > self._flow["expires_in"]:
                self._flow = None
                raise OutlookError("El código de Microsoft venció. Usa vincular_outlook otra vez.")
            interval = int(self._flow.get("interval", 5))
            if self._last_poll and now - self._last_poll < interval:
                return {"estado": "pendiente", "reintentar_en_segundos": interval}
            self._last_poll = now
            token = await asyncio.to_thread(self._http,
                "https://login.microsoftonline.com/consumers/oauth2/v2.0/token", "POST",
                form={"client_id": self.client_id,
                      "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
                      "device_code": self._flow["device_code"]})
            if token.get("error") in {"authorization_pending", "slow_down"}:
                if token["error"] == "slow_down":
                    self._flow["interval"] = interval + 5
                return {"estado": "pendiente", "reintentar_en_segundos": self._flow.get("interval", 5)}
            if not token.get("access_token"):
                self._flow = None
                raise OutlookError("El inicio de sesión no se completó; inicia de nuevo la vinculación.")
            await asyncio.to_thread(self._save_token, token)
            self._flow = None
            return await self._request_locked("GET", "/me", query={"$select": "displayName,mail,userPrincipalName"})

    async def request(self, method: str, path: str, *, body: dict[str, Any] | None = None,
                      query: dict[str, str] | None = None) -> dict[str, Any]:
        self._configured()
        async with self._lock:
            return await self._request_locked(method, path, body=body, query=query)

    async def _request_locked(self, method: str, path: str, *, body: dict[str, Any] | None = None,
                              query: dict[str, str] | None = None) -> dict[str, Any]:
        if not self.token_path.exists():
            raise OutlookError("Outlook/Hotmail no está vinculado. Usa vincular_outlook y completa el inicio de sesión.")
        try:
            token = json.loads(self.token_path.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            raise OutlookError("No se pudo leer la sesión de Outlook. Vuelve a vincularla.") from None
        if float(token.get("expires_at", 0)) < time.time() + 60:
            refreshed = await asyncio.to_thread(self._http,
                "https://login.microsoftonline.com/consumers/oauth2/v2.0/token", "POST",
                form={"client_id": self.client_id, "grant_type": "refresh_token",
                      "refresh_token": token.get("refresh_token", ""), "scope": self.scopes})
            if not refreshed.get("access_token"):
                raise OutlookError("La sesión de Outlook venció. Vuelve a vincularla.")
            refreshed.setdefault("refresh_token", token.get("refresh_token", ""))
            await asyncio.to_thread(self._save_token, refreshed)
            token = refreshed
        if not path.startswith("/me"):
            raise OutlookError("Solo se permite operar la cuenta personal autenticada.")
        url = "https://graph.microsoft.com/v1.0" + path
        if query:
            url += "?" + urllib.parse.urlencode(query)
        return await asyncio.to_thread(self._http, url, method, body=body, token=token["access_token"])
