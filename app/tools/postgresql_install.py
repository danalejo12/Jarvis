from __future__ import annotations

import asyncio
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any
import webbrowser

from app.core.logging_setup import get_logger
from app.interfaces.tool import RiskLevel, Tool, ToolResult
from app.tools.process_utils import run_subprocess

log = get_logger("postgresql_install")

POSTGRESQL_DOWNLOAD_PAGE = "https://www.postgresql.org/download/windows/"
DEFAULT_WINGET_TIMEOUT_SECONDS = 900
WINGET_MAX_RETRIES = 2


@dataclass(frozen=True)
class InstallerCandidate:
    path: Path
    source: str


class InstallPostgreSQLTool(Tool):
    name = "instalar_postgresql"
    description = (
        "Intenta instalar PostgreSQL 18 con winget y, si falla o expira, "
        "busca instaladores descargados en Downloads, abre el instalador "
        "si existe o, en su defecto, abre la página oficial de descarga. "
        "Devuelve un diagnóstico claro del estado."
    )
    risk_level = RiskLevel.MEDIUM
    input_schema = {
        "type": "object",
        "properties": {
            "timeout": {"type": "number", "description": "Timeout de winget en segundos (default 900)."},
            "downloads_dir": {"type": "string", "description": "Ruta alternativa a Downloads."},
        },
        "required": [],
    }

    def confirmation_details(self, parameters: dict[str, Any]) -> str:
        return (
            "Objetivo: PostgreSQL 18\n"
            f"Timeout winget: {parameters.get('timeout', DEFAULT_WINGET_TIMEOUT_SECONDS)}s\n"
            f"Downloads: {parameters.get('downloads_dir') or self._downloads_dir()}\n"
            f"Página oficial: {POSTGRESQL_DOWNLOAD_PAGE}\n"
        )

    async def execute(self, **kwargs: Any) -> ToolResult:
        timeout = self._timeout(kwargs.get("timeout"))
        downloads_dir = self._downloads_dir(kwargs.get("downloads_dir"))
        log.info("[postgresql_install] inicio flujo: winget -> downloads -> browser")
        log.debug("[postgresql_install] parametros timeout=%s downloads_dir=%s", timeout, downloads_dir)

        winget_result = await self._try_winget(timeout)
        if winget_result["status"] == "success":
            return ToolResult(success=True, output=self._format_result(winget_result))

        log.warning("[postgresql_install] winget no completó; activando fallback")
        installer = self._find_downloaded_installer(downloads_dir)
        if installer is not None:
            launch_result = await self._launch_installer(installer)
            return ToolResult(
                success=launch_result["success"],
                output=self._format_result(winget_result, launch_result),
            )

        opened = await self._open_official_page(POSTGRESQL_DOWNLOAD_PAGE)
        next_step = (
            "No se encontró un instalador de PostgreSQL en Downloads. "
            "Abrí la página oficial para Windows y debes descargar el instalador manualmente: "
            f"{POSTGRESQL_DOWNLOAD_PAGE}"
        )
        fallback = {
            "status": "official_page_opened",
            "success": opened,
            "url": POSTGRESQL_DOWNLOAD_PAGE,
            "next_step": next_step,
        }
        return ToolResult(success=opened, output=self._format_result(winget_result, fallback))

    @staticmethod
    def _timeout(raw: Any) -> float:
        try:
            return max(1.0, float(raw)) if raw is not None else DEFAULT_WINGET_TIMEOUT_SECONDS
        except (TypeError, ValueError):
            return DEFAULT_WINGET_TIMEOUT_SECONDS

    def _downloads_dir(self, raw: Any | None = None) -> Path:
        if raw:
            return Path(raw).expanduser()
        home = Path(os.environ.get("USERPROFILE") or Path.home())
        return home / "Downloads"

    async def _try_winget(self, timeout: float) -> dict[str, Any]:
        comando = [
            "winget",
            "install",
            "--id",
            "PostgreSQL.PostgreSQL.18",
            "--silent",
            "--accept-package-agreements",
            "--accept-source-agreements",
        ]
        for attempt in range(1, WINGET_MAX_RETRIES + 1):
            log.info("[postgresql_install] winget attempt %s/%s", attempt, WINGET_MAX_RETRIES)
            resultado = await run_subprocess(*comando, timeout_seconds=timeout)
            if resultado.timed_out:
                log.warning("[postgresql_install] winget timeout tras %ss", timeout)
                if attempt < WINGET_MAX_RETRIES:
                    continue
                return {
                    "status": "timeout",
                    "success": False,
                    "command": " ".join(comando),
                    "timeout": timeout,
                    "attempt": attempt,
                    "stdout": resultado.stdout,
                    "stderr": resultado.stderr,
                }
            if resultado.returncode != 0:
                log.warning("[postgresql_install] winget retornó código %s", resultado.returncode)
                if attempt < WINGET_MAX_RETRIES:
                    continue
                return {
                    "status": "failed",
                    "success": False,
                    "command": " ".join(comando),
                    "returncode": resultado.returncode,
                    "attempt": attempt,
                    "stdout": resultado.stdout,
                    "stderr": resultado.stderr,
                }
            log.info("[postgresql_install] winget completó instalación de PostgreSQL 18")
            return {
                "status": "success",
                "success": True,
                "command": " ".join(comando),
                "returncode": resultado.returncode,
                "attempt": attempt,
                "stdout": resultado.stdout,
                "stderr": resultado.stderr,
            }

        return {"status": "failed", "success": False, "command": " ".join(comando), "attempt": WINGET_MAX_RETRIES}

    def _find_downloaded_installer(self, downloads_dir: Path) -> InstallerCandidate | None:
        log.info("[postgresql_install] buscando instalador en Downloads: %s", downloads_dir)
        if not downloads_dir.exists():
            log.info("[postgresql_install] Downloads no existe: %s", downloads_dir)
            return None

        candidates: list[Path] = []
        patterns = ("*.exe", "*.msi")
        for pattern in patterns:
            candidates.extend(downloads_dir.glob(pattern))

        ranked: list[tuple[float, Path]] = []
        for candidate in candidates:
            name = candidate.name.lower()
            if any(token in name for token in ("postgres", "postgresql", "edb", "stack builder")):
                try:
                    ranked.append((candidate.stat().st_mtime, candidate))
                except OSError:
                    log.warning("[postgresql_install] no se pudo leer metadata de %s", candidate)
                    continue

        if not ranked:
            log.info("[postgresql_install] no se detectaron instaladores de PostgreSQL en Downloads")
            return None

        ranked.sort(reverse=True)
        chosen = ranked[0][1]
        log.info("[postgresql_install] instalador detectado en Downloads: %s", chosen)
        return InstallerCandidate(path=chosen, source="downloads")

    async def _launch_installer(self, installer: InstallerCandidate) -> dict[str, Any]:
        log.info("[postgresql_install] lanzando instalador: %s", installer.path)
        try:
            await asyncio.to_thread(os.startfile, str(installer.path))  # noqa: S606
        except OSError as exc:
            log.exception("[postgresql_install] no se pudo lanzar instalador %s", installer.path)
            return {
                "status": "installer_launch_failed",
                "success": False,
                "installer": str(installer.path),
                "error": str(exc),
            }
        log.info("[postgresql_install] instalador lanzado correctamente: %s", installer.path)
        return {"status": "installer_launched", "success": True, "installer": str(installer.path)}

    async def _open_official_page(self, url: str) -> bool:
        log.info("[postgresql_install] abriendo página oficial: %s", url)
        try:
            opened = await asyncio.to_thread(webbrowser.open, url)
            log.info("[postgresql_install] navegador abrió página oficial: %s", opened)
            return bool(opened)
        except OSError:
            log.exception("[postgresql_install] no se pudo abrir página oficial")
            return False

    @staticmethod
    def _format_result(*parts: dict[str, Any]) -> str:
        lines: list[str] = []
        for part in parts:
            if not part:
                continue
            status = part.get("status", "unknown")
            lines.append(f"Estado: {status}")
            if "attempt" in part:
                lines.append(f"Intento: {part['attempt']}")
            if "command" in part:
                lines.append(f"Comando: {part['command']}")
            if "returncode" in part:
                lines.append(f"Código de salida: {part['returncode']}")
            if part.get("status") == "timeout":
                lines.append(f"Timeout: {part.get('timeout')}s")
            if part.get("installer"):
                lines.append(f"Instalador: {part['installer']}")
            if part.get("url"):
                lines.append(f"URL: {part['url']}")
            if part.get("next_step"):
                lines.append(f"Siguiente paso: {part['next_step']}")
            stdout = (part.get("stdout") or "").strip()
            stderr = (part.get("stderr") or "").strip()
            if stdout:
                lines.append(f"stdout: {stdout[:1200]}")
            if stderr:
                lines.append(f"stderr: {stderr[:1200]}")
            lines.append("")
        return "\n".join(lines).strip()
