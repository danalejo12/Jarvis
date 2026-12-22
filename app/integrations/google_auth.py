from __future__ import annotations

from pathlib import Path
import json
import os
from typing import Any

from app.core.logging_setup import get_logger

log = get_logger("google_auth")

# Alcance mínimo real para lo que las tools necesitan — no el genérico
# "acceso total a Gmail" que Google también ofrece. `gmail.send` es
# necesario aparte de `gmail.readonly` porque son permisos separados en la
# consola de Google (leer no habilita enviar).
GMAIL_SCOPES = [
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.send",
]
SCOPES = GMAIL_SCOPES + [
    "https://www.googleapis.com/auth/calendar.events",
    "https://www.googleapis.com/auth/calendar.readonly",
]


class GoogleAuthError(RuntimeError):
    """`credentials.json` falta, o el usuario nunca completó el consentimiento OAuth."""


EXPIRED_MESSAGE = (
    "Google caducó o revocó el permiso de tu cuenta. Pídeme «conecta mi Gmail» (autorizar_gmail) y acepta en el "
    "navegador. Si ocurre cada 7 días, la app de Google Cloud está en modo «Testing»: publícala («In production»)."
)


def _save_token(token_path: Path, content: str) -> None:
    """Atómico: un corte a mitad de escritura no puede dejar el token vacío."""
    token_path.parent.mkdir(parents=True, exist_ok=True)
    temporary = token_path.with_suffix(".tmp")
    temporary.write_text(content, encoding="utf-8")
    os.replace(temporary, token_path)


def load_credentials(credentials_path: Path, token_path: Path, *,
                     scopes: list[str] | None = None, reauthorize: bool = False) -> Any:
    """Devuelve credenciales OAuth válidas para Gmail/Calendar.

    Primera vez: exige `credentials.json` (OAuth client ID "Desktop app"
    de Google Cloud Console — ver README, sección "Gmail y Calendar") y
    abre el navegador local UNA vez para que el usuario dé su
    consentimiento; el resultado se cachea en `token_path` así las
    próximas llamadas no vuelven a abrir nada mientras el refresh token
    siga vigente. Pensado para llamarse desde un hilo aparte
    (`asyncio.to_thread`) — bloquea hasta que el navegador confirma.
    """
    try:
        from google.auth.exceptions import RefreshError
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
        from google_auth_oauthlib.flow import InstalledAppFlow
    except ImportError as exc:
        raise GoogleAuthError(
            "Faltan las librerías de Google. Instalá con: pip install -e \".[google]\""
        ) from exc

    requested = scopes or SCOPES
    creds = None
    if token_path.exists() and not reauthorize:
        if scopes:
            stored = json.loads(token_path.read_text(encoding="utf-8"))
            if not set(requested).issubset(set(stored.get("scopes", []))):
                raise GoogleAuthError("Faltan permisos de gestión de Gmail. Usa autorizar_gmail para ampliar el consentimiento; el token actual se conserva.")
        creds = Credentials.from_authorized_user_file(str(token_path), requested)

    if creds is not None and creds.valid:
        return creds

    if creds is not None and creds.expired and creds.refresh_token:
        try:
            creds.refresh(Request())
        except RefreshError as exc:
            if "invalid_grant" in str(exc):
                raise GoogleAuthError(EXPIRED_MESSAGE) from exc
            raise
        _save_token(token_path, creds.to_json())
        return creds

    if not credentials_path.exists():
        raise GoogleAuthError(
            f"No existe '{credentials_path}'. Generá un OAuth client ID (tipo 'Desktop app') "
            "en Google Cloud Console, descargalo con ese nombre, y volvé a intentar — "
            "ver README, sección 'Gmail y Calendar'."
        )

    flow = InstalledAppFlow.from_client_secrets_file(str(credentials_path), requested)
    creds = flow.run_local_server(port=0)
    _save_token(token_path, creds.to_json())
    log.info("Autenticación de Google completada — token guardado en '%s'.", token_path)
    return creds


def build_service(name: str, version: str, credentials_path: Path, token_path: Path,
                  *, scopes: list[str] | None = None) -> Any:
    """Construye un cliente autenticado de la API de Google pedida
    (`build_service("gmail", "v1", ...)`, `build_service("calendar", "v3", ...)`)."""
    from googleapiclient.discovery import build

    extra = {"scopes": scopes} if scopes is not None else {}
    creds = load_credentials(credentials_path, token_path, **extra)
    return build(name, version, credentials=creds)


class GoogleServiceMixin:
    """Mixin compartido por las tools de Gmail/Calendar: cachea el cliente
    autenticado entre llamadas de una misma instancia, y lo construye lazy
    — la autenticación (y el navegador, la primera vez que se usa) corre
    recién en el primer `execute()` real, nunca al registrar la tool.

    Subclases fijan `_api_name`/`_api_version` (ej. "gmail"/"v1")."""

    _api_name: str
    _api_version: str
    _required_scopes: tuple[str, ...] = ()

    def __init__(self, credentials_path: Path, token_path: Path, service: Any | None = None) -> None:
        self._credentials_path = credentials_path
        self._token_path = token_path
        self._service = service
        self._token_version: int | None = None  # None: servicio inyectado

    def _is_stale(self) -> bool:
        """El cliente cacheado ya no vale: se reautorizó o su acceso expiró."""
        if self._token_version is None:
            return False
        try:
            changed = self._token_path.stat().st_mtime_ns != self._token_version
        except OSError:
            return True
        credentials = getattr(getattr(self._service, "_http", None), "credentials", None)
        return changed or getattr(credentials, "expired", False) is True

    def _get_service(self) -> Any:
        if self._service is None or self._is_stale():
            extra = {"scopes": list(self._required_scopes)} if self._required_scopes else {}
            self._service = build_service(self._api_name, self._api_version, self._credentials_path, self._token_path, **extra)
            self._token_version = self._token_path.stat().st_mtime_ns if self._token_path.exists() else None
        return self._service
