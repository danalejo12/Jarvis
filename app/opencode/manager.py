"""Gestor de sesiones opencode para JARVIS.

Permite invocar opencode como subproceso para trabajar de manera autónoma
en proyectos de software. Cada sesión corre opencode con un task específico,
y el manager registra logs, estado y resultados.
"""
from __future__ import annotations

import asyncio
import json
import os
import subprocess
import time
import uuid
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Callable

from app.application.events import Event, EventBus
from app.core.logging_setup import get_logger

log = get_logger("opencode_manager")

OPENCODE_BIN = Path.home() / ".opencode" / "bin" / "opencode.exe"
SESSIONS_DIR = Path.cwd() / "data" / "opencode_sessions"
QUEUE_FILE = Path.cwd() / "data" / "opencode_queue.json"
DEFAULT_MODEL = "openrouter/meta-llama/llama-3.3-70b-instruct"

# `--agent jarvis-autonomous` solo resuelve si opencode encuentra la
# definición del agente en el árbol de búsqueda de SU proceso — que incluye
# `.opencode/agent/` del directorio en el que corre (el proyecto del
# usuario, ver `create_session`) y, sin importar el cwd, `~/.config/opencode/
# agent/` (confirmado corriendo `opencode agent list` desde una carpeta sin
# ningún `.opencode` propio). Como `ruta_proyecto` puede ser CUALQUIER
# carpeta — no el repo de JARVIS — el agente tiene que existir también ahí,
# o la sesión falla en cualquier proyecto que no sea JARVIS mismo.
_PROJECT_AGENT_FILE = Path(__file__).resolve().parents[2] / ".opencode" / "agent" / "jarvis-autonomous.md"
_GLOBAL_AGENT_DIR = Path.home() / ".config" / "opencode" / "agent"


class SessionStatus(str, Enum):
    CREATED = "created"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


@dataclass
class OpenCodeSession:
    session_id: str
    project_path: str
    task: str
    status: SessionStatus = SessionStatus.CREATED
    created_at: str = ""
    started_at: str = ""
    completed_at: str = ""
    log_file: str = ""
    error: str = ""
    exit_code: int | None = None
    result_summary: str = ""
    tags: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["status"] = self.status.value
        return d

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> OpenCodeSession:
        data["status"] = SessionStatus(data.get("status", "created"))
        return cls(**data)


class OpenCodeManager:
    """Gestiona sesiones autónomas de opencode.

    Cada sesión es un subproceso de opencode que recibe un task y trabaja
    de forma autónoma. El manager permite crear, monitorear, pausar y
    cancelar sesiones.

    El manager es thread-safe y puede ser usado desde el event loop de
    asyncio o desde threads normales.
    """

    def __init__(
        self,
        opencode_bin: Path | None = None,
        sessions_dir: Path | None = None,
        queue_file: Path | None = None,
        on_status_change: Callable[[str, SessionStatus], None] | None = None,
        event_bus: EventBus | None = None,
    ) -> None:
        self._bin = opencode_bin or OPENCODE_BIN
        self._sessions_dir = sessions_dir or SESSIONS_DIR
        self._sessions_dir.mkdir(parents=True, exist_ok=True)
        # Separado de `sessions_dir` (mismo motivo: tests aislados que no
        # toquen `data/opencode_queue.json` del repo real) en vez de
        # derivarlo de `sessions_dir` — el layout por defecto de los dos
        # sigue siendo el documentado en `.opencode/skills/jarvis-bridge/`.
        self._queue_file = queue_file or QUEUE_FILE
        self._sessions: dict[str, OpenCodeSession] = {}
        self._processes: dict[str, subprocess.Popen] = {}
        self._on_status_change = on_status_change
        self._event_bus = event_bus
        self._env = self._build_env()
        self._load_sessions()

    def _build_env(self) -> dict[str, str]:
        """Construye el entorno para el subprocess de opencode.
        Hereda las variables del proceso actual y carga las API keys
        desde el .env de JARVIS si no están en el entorno."""
        env = os.environ.copy()
        # Buscar .env en la raíz del proyecto JARVIS (siempre)
        jarvis_root = Path(__file__).resolve().parent.parent.parent
        env_path = jarvis_root / ".env"
        if env_path.exists():
            for line in env_path.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                if "=" in line:
                    key, _, value = line.partition("=")
                    key = key.strip()
                    value = value.strip().strip('"').strip("'")
                    if key and value and key not in env:
                        env[key] = value
        return env

    # --- API pública ---------------------------------------------------

    def create_session(
        self,
        project_path: str,
        task: str,
        tags: list[str] | None = None,
    ) -> OpenCodeSession:
        """Crea una nueva sesión de opencode sin ejecutarla aún."""
        session_id = f"oc_{uuid.uuid4().hex[:12]}"
        now = datetime.now(timezone.utc).isoformat()
        log_file = self._sessions_dir / f"{session_id}.log"

        session = OpenCodeSession(
            session_id=session_id,
            project_path=str(Path(project_path).resolve()),
            task=task,
            created_at=now,
            log_file=str(log_file),
            tags=tags or [],
        )
        self._sessions[session_id] = session
        self._save_sessions()
        log.info("Sesión opencode creada: %s en %s", session_id, project_path)
        return session

    def start_session(self, session_id: str, loop: asyncio.AbstractEventLoop) -> bool:
        """Ejecuta una sesión de opencode como subproceso, SIN bloquear —
        lanza el Popen y devuelve el control al toque; el estado final
        (completada/fallida) se conoce después a través de `get_session`/
        `list_sessions` y del evento `opencode.session_status` (ver
        `_notify_status`), nunca esperando acá. Es LA forma correcta de
        arrancar una sesión que puede tardar horas — `start_session_sync`
        bloquea al llamador ese tiempo entero, inutilizable desde la tool de
        chat (congelaría todo JARVIS) o desde el puente de la GUI
        (congelaría la ventana).

        `loop` es explícito porque este método se llama tanto desde una
        tool async que YA corre en el loop de JARVIS (`OpenCodeStartTool`)
        como desde el puente síncrono de pywebview, en otro thread
        (`JarvisWindow.oc_start_session`) — ahí `asyncio.get_event_loop()`
        no tiene ningún loop que devolver. Agendar con
        `call_soon_threadsafe` funciona sin importar desde qué thread se
        llama."""
        session = self._sessions.get(session_id)
        if session is None or session.status != SessionStatus.CREATED:
            return False

        if not self._bin.exists():
            session.status = SessionStatus.FAILED
            session.error = f"Binario de opencode no encontrado: {self._bin}"
            self._save_sessions()
            return False

        project = Path(session.project_path)
        if not project.exists():
            session.status = SessionStatus.FAILED
            session.error = f"Directorio del proyecto no existe: {session.project_path}"
            self._save_sessions()
            return False

        # Recién acá, no en `__init__`: instalar el agente global es un
        # efecto de lado sobre `~/.config/opencode/` del usuario — no tiene
        # sentido pagarlo en cada arranque de JARVIS si nunca llega a
        # arrancar una sesión de verdad.
        _ensure_global_agent()

        session.status = SessionStatus.RUNNING
        session.started_at = datetime.now(timezone.utc).isoformat()
        self._notify_status(session)

        try:
            log_file = Path(session.log_file)
            log_file.parent.mkdir(parents=True, exist_ok=True)

            cmd = [
                str(self._bin),
                "run",
                "--auto",
                "-m", DEFAULT_MODEL,
                "--agent", "jarvis-autonomous",
                session.task,
            ]

            # El hijo hereda su propia copia del handle del log: el padre
            # lo cierra apenas arranca el proceso (antes quedaba abierto
            # para siempre, uno por sesión, también si Popen fallaba).
            with open(log_file, "w", encoding="utf-8") as fh:
                proc = subprocess.Popen(
                    cmd,
                    cwd=str(project),
                    stdout=fh,
                    stderr=subprocess.STDOUT,
                    creationflags=subprocess.CREATE_NO_WINDOW,
                    env=self._env,
                    encoding="utf-8",
                    errors="replace",
                )
            self._processes[session_id] = proc

            self._save_sessions()
            log.info("Sesión opencode iniciada: %s (PID %d)", session_id, proc.pid)

            # Monitoreo en background, en el loop correcto sin importar
            # desde qué thread se llamó a este método.
            loop.call_soon_threadsafe(lambda: loop.create_task(self._monitor_process(session_id)))
            return True

        except Exception as exc:
            session.status = SessionStatus.FAILED
            session.error = str(exc)
            self._save_sessions()
            log.error("Error iniciando sesión %s: %s", session_id, exc)
            return False

    def start_session_sync(self, session_id: str) -> bool:
        """Versión síncrona de start_session para usar desde threads."""
        session = self._sessions.get(session_id)
        if session is None or session.status != SessionStatus.CREATED:
            return False

        if not self._bin.exists():
            session.status = SessionStatus.FAILED
            session.error = f"Binario de opencode no encontrado: {self._bin}"
            self._save_sessions()
            return False

        project = Path(session.project_path)
        if not project.exists():
            session.status = SessionStatus.FAILED
            session.error = f"Directorio del proyecto no existe: {session.project_path}"
            self._save_sessions()
            return False

        _ensure_global_agent()

        session.status = SessionStatus.RUNNING
        session.started_at = datetime.now(timezone.utc).isoformat()
        self._notify_status(session)

        try:
            log_file = Path(session.log_file)
            log_file.parent.mkdir(parents=True, exist_ok=True)

            cmd = [
                str(self._bin),
                "run",
                "--auto",
                "-m", DEFAULT_MODEL,
                "--agent", "jarvis-autonomous",
                session.task,
            ]

            # Ver start_session: el handle del padre se cierra al arrancar.
            with open(log_file, "w", encoding="utf-8") as fh:
                proc = subprocess.Popen(
                    cmd,
                    cwd=str(project),
                    stdout=fh,
                    stderr=subprocess.STDOUT,
                    creationflags=subprocess.CREATE_NO_WINDOW,
                    env=self._env,
                    encoding="utf-8",
                    errors="replace",
                )
            self._processes[session_id] = proc

            self._save_sessions()
            log.info("Sesión opencode iniciada (sync): %s (PID %d)", session_id, proc.pid)

            # Esperar a que termine
            proc.wait()

            session.exit_code = proc.returncode
            if proc.returncode == 0:
                session.status = SessionStatus.COMPLETED
            else:
                session.status = SessionStatus.FAILED
                session.error = f"opencode terminó con código {proc.returncode}"
            session.completed_at = datetime.now(timezone.utc).isoformat()

            self._generate_summary(session)
            self._notify_status(session)
            self._save_sessions()
            self._processes.pop(session_id, None)
            return True

        except Exception as exc:
            session.status = SessionStatus.FAILED
            session.error = str(exc)
            session.completed_at = datetime.now(timezone.utc).isoformat()
            self._save_sessions()
            log.error("Error en sesión sync %s: %s", session_id, exc)
            return False

    def cancel_session(self, session_id: str) -> bool:
        """Cancela una sesión en ejecución."""
        session = self._sessions.get(session_id)
        if session is None:
            return False

        proc = self._processes.get(session_id)
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()

        session.status = SessionStatus.CANCELLED
        session.completed_at = datetime.now(timezone.utc).isoformat()
        self._notify_status(session)
        self._save_sessions()
        self._processes.pop(session_id, None)
        log.info("Sesión opencode cancelada: %s", session_id)
        return True

    def get_session(self, session_id: str) -> OpenCodeSession | None:
        return self._sessions.get(session_id)

    def list_sessions(self, status: SessionStatus | None = None) -> list[OpenCodeSession]:
        sessions = list(self._sessions.values())
        if status is not None:
            sessions = [s for s in sessions if s.status == status]
        return sorted(sessions, key=lambda s: s.created_at, reverse=True)

    def get_session_log(self, session_id: str, tail: int = 100) -> str:
        """Lee las últimas N líneas del log de una sesión."""
        session = self._sessions.get(session_id)
        if session is None:
            return ""
        log_path = Path(session.log_file)
        if not log_path.exists():
            return ""
        lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()
        return "\n".join(lines[-tail:])

    def get_running_sessions(self) -> list[OpenCodeSession]:
        return self.list_sessions(SessionStatus.RUNNING)

    def cleanup_completed(self, max_age_days: int = 30) -> int:
        """Elimina sesiones completadas viejas."""
        cutoff = time.time() - (max_age_days * 86400)
        to_remove = []
        for sid, session in self._sessions.items():
            if session.status in (SessionStatus.COMPLETED, SessionStatus.CANCELLED, SessionStatus.FAILED):
                if session.completed_at:
                    try:
                        dt = datetime.fromisoformat(session.completed_at)
                        if dt.timestamp() < cutoff:
                            to_remove.append(sid)
                    except ValueError:
                        pass
        for sid in to_remove:
            del self._sessions[sid]
        if to_remove:
            self._save_sessions()
        return len(to_remove)

    # --- Crear sesión directamente con start --------------------------

    def run_task(
        self,
        project_path: str,
        task: str,
        tags: list[str] | None = None,
    ) -> OpenCodeSession:
        """Crea y ejecuta una sesión de opencode de forma síncrona."""
        session = self.create_session(project_path, task, tags)
        self.start_session_sync(session.session_id)
        return self._sessions[session.session_id]

    # --- Internos -----------------------------------------------------

    async def _monitor_process(self, session_id: str) -> None:
        """Monitorea un subproceso en background."""
        proc = self._processes.get(session_id)
        if proc is None:
            return

        while proc.poll() is None:
            await asyncio.sleep(2)

        session = self._sessions.get(session_id)
        if session is None:
            return

        session.exit_code = proc.returncode
        if proc.returncode == 0:
            session.status = SessionStatus.COMPLETED
        else:
            session.status = SessionStatus.FAILED
            session.error = f"opencode terminó con código {proc.returncode}"
        session.completed_at = datetime.now(timezone.utc).isoformat()

        self._generate_summary(session)
        self._notify_status(session)
        self._save_sessions()
        self._processes.pop(session_id, None)
        log.info("Sesión opencode terminada: %s (exit=%d)", session_id, proc.returncode)

    def _generate_summary(self, session: OpenCodeSession) -> None:
        """Genera un resumen básico de la sesión desde el log."""
        log_path = Path(session.log_file)
        if not log_path.exists():
            return
        try:
            content = log_path.read_text(encoding="utf-8", errors="replace")
            lines = content.strip().splitlines()
            # Tomar las últimas 20 líneas como resumen
            tail = lines[-20:] if len(lines) > 20 else lines
            session.result_summary = "\n".join(tail)
        except Exception:
            session.result_summary = "(No se pudo generar resumen)"

    def _notify_status(self, session: OpenCodeSession) -> None:
        if self._on_status_change is not None:
            try:
                self._on_status_change(session.session_id, session.status)
            except Exception:
                pass
        # El punto entero de dejar una sesión corriendo "sola por horas" es
        # que, cuando termina, alguien se entere sin tener que ir a
        # preguntarle a JARVIS — `JarvisWindow` se suscribe a este evento
        # para avisar en el chat (y por voz) apenas una sesión llega a un
        # estado terminal, ver `_on_opencode_status`.
        if self._event_bus is not None:
            try:
                self._event_bus.publish(Event("opencode.session_status", session.to_dict()))
            except Exception:
                log.debug("No se pudo publicar el evento de estado de opencode.", exc_info=True)

    def _save_sessions(self) -> None:
        try:
            data = {sid: s.to_dict() for sid, s in self._sessions.items()}
            self._queue_file.parent.mkdir(parents=True, exist_ok=True)
            self._queue_file.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        except Exception as exc:
            log.warning("No se pudieron guardar las sesiones: %s", exc)

    def _load_sessions(self) -> None:
        if not self._queue_file.exists():
            return
        try:
            data = json.loads(self._queue_file.read_text(encoding="utf-8"))
            for sid, sdata in data.items():
                try:
                    self._sessions[sid] = OpenCodeSession.from_dict(sdata)
                except Exception:
                    pass
            log.info("Sesiones opencode cargadas: %d", len(self._sessions))
        except Exception as exc:
            log.warning("No se pudieron cargar las sesiones: %s", exc)


def _ensure_global_agent() -> None:
    """Copia `.opencode/agent/jarvis-autonomous.md` (del repo de JARVIS) a
    `~/.config/opencode/agent/` si falta o cambió.

    `opencode run --agent jarvis-autonomous` solo encuentra ese agente si
    está definido en `.opencode/agent/` del directorio en el que corre, O en
    `~/.config/opencode/agent/` (global, sin importar el cwd — verificado en
    vivo con `opencode agent list` desde una carpeta sin ningún `.opencode`
    propio). Como cada sesión corre con `cwd=ruta_proyecto` — CUALQUIER
    carpeta que el usuario elija, no necesariamente el repo de JARVIS — sin
    esto el agente solo funcionaría para trabajar sobre JARVIS mismo. La
    definición del repo es la única fuente de verdad; esto solo la refleja
    hacia afuera, nunca al revés. Best-effort: un disco de solo lectura o
    sin permisos no debe impedir que JARVIS arranque."""
    if not _PROJECT_AGENT_FILE.exists():
        return
    try:
        contenido = _PROJECT_AGENT_FILE.read_text(encoding="utf-8")
        destino = _GLOBAL_AGENT_DIR / _PROJECT_AGENT_FILE.name
        if destino.exists() and destino.read_text(encoding="utf-8") == contenido:
            return
        _GLOBAL_AGENT_DIR.mkdir(parents=True, exist_ok=True)
        destino.write_text(contenido, encoding="utf-8")
        log.info("Agente 'jarvis-autonomous' instalado globalmente en %s", destino)
    except OSError as exc:
        log.warning("No se pudo instalar el agente opencode globalmente: %s", exc)
