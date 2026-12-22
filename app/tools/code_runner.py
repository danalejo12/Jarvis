"""Ejecución de código y previsualización (coworking de programación).

Tres tools:

- `ejecutar_codigo` (HIGH): guarda un script Python/JavaScript/HTML en un
  proyecto dentro de `<workspace>/jarvis_code/<proyecto>/` y lo ejecuta con
  timeout. Devuelve stdout/stderr y la lista de archivos que el código
  generó (gráficos, CSV, HTML...), con rutas absolutas para que las
  interfaces (Telegram) los puedan enviar.
- `mostrar_preview` (LOW sin comando / HIGH con comando): levanta un
  servidor para el proyecto — estático (HTML/JS/CSS) o el comando que el
  proyecto necesite (`python app.py`, `npm run dev`...) — y saca una
  captura de la página con Edge headless.
- `detener_preview` (LOW): apaga el servidor de un proyecto.

Todo el código corre con los permisos del usuario: por eso ejecutar y
levantar un comando son HIGH (el `PermissionManager` pide confirmación).
El servidor escucha solo en 127.0.0.1 salvo `PREVIEW_LAN=true`.
"""

from __future__ import annotations

import asyncio
import http.server
import os
import re
import shlex
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import Any

from app.core.logging_setup import get_logger
from app.interfaces.tool import RiskLevel, Tool, ToolResult
from app.tools.process_utils import run_subprocess

log = get_logger("code_runner")

_CODE_DIRNAME = "jarvis_code"
_DEFAULT_TIMEOUT = 60
_MAX_TIMEOUT = 300
_MAX_OUTPUT_CHARS = 6000
_DEFAULT_FILES = {"python": "main.py", "javascript": "main.js", "html": "index.html"}
_EDGE_PATHS = (
    Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Microsoft/Edge/Application/msedge.exe",
    Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Microsoft/Edge/Application/msedge.exe",
)


def _slug(nombre: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "-", nombre.strip()).strip("-").lower()
    return slug[:60] or "proyecto"


def _truncate(texto: str) -> str:
    texto = texto.strip()
    if len(texto) > _MAX_OUTPUT_CHARS:
        return texto[:_MAX_OUTPUT_CHARS] + "\n[...truncado...]"
    return texto


def _snapshot(directorio: Path) -> dict[Path, float]:
    return {p: p.stat().st_mtime for p in directorio.rglob("*") if p.is_file() and "node_modules" not in p.parts and directorio in p.resolve().parents}


def _lan_ip() -> str | None:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))
            return s.getsockname()[0]
    except OSError:
        return None


def _port_open(port: int) -> bool:
    # IPv4 e IPv6: `python -m http.server` y muchos dev servers escuchan en `::`.
    for family, host in ((socket.AF_INET, "127.0.0.1"), (socket.AF_INET6, "::1")):
        try:
            with socket.socket(family, socket.SOCK_STREAM) as s:
                s.settimeout(0.3)
                if s.connect_ex((host, port)) == 0:
                    return True
        except OSError:
            continue
    return False


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class CodeWorkspace:
    """Carpeta raíz de los proyectos de código de JARVIS."""

    def __init__(self, workspace: Path) -> None:
        self.workspace = workspace.resolve()
        self.root = (workspace / _CODE_DIRNAME).resolve()

    def folder(self, ruta: str) -> Path:
        """Carpeta existente del usuario DENTRO del workspace (ruta absoluta o
        relativa al workspace) para ejecutar código sobre sus archivos."""
        candidata = Path(ruta)
        destino = (candidata if candidata.is_absolute() else self.workspace / candidata).resolve()
        if destino != self.workspace and self.workspace not in destino.parents:
            raise ValueError("La carpeta debe estar dentro del workspace.")
        if not destino.is_dir():
            raise ValueError(f"La carpeta no existe: {destino}")
        return destino

    def project(self, nombre: str | None) -> Path:
        ruta = (self.root / _slug(nombre or "proyecto")).resolve()
        if self.root not in ruta.parents:
            raise ValueError("Nombre de proyecto inválido.")
        ruta.mkdir(parents=True, exist_ok=True)
        return ruta


class _QuietHandler(http.server.SimpleHTTPRequestHandler):
    def do_GET(self) -> None:
        target = Path(self.translate_path(self.path)).resolve()
        root = Path(self.directory).resolve()
        if target != root and root not in target.parents:
            self.send_error(403)
            return
        super().do_GET()

    def do_HEAD(self) -> None:
        target = Path(self.translate_path(self.path)).resolve()
        root = Path(self.directory).resolve()
        if target != root and root not in target.parents:
            self.send_error(403)
            return
        super().do_HEAD()

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002 — firma de la stdlib
        return


@dataclass
class _Preview:
    port: int
    directory: Path
    server: http.server.ThreadingHTTPServer | None = None
    process: subprocess.Popen[bytes] | None = None
    log_path: Path | None = None
    started: float = field(default_factory=time.monotonic)


class PreviewManager:
    """Servidores de preview vivos, uno por proyecto."""

    def __init__(self, allow_lan: bool | None = None) -> None:
        if allow_lan is None:
            allow_lan = os.getenv("PREVIEW_LAN", "").strip().lower() in {"1", "true", "yes", "si", "sí"}
        self._host = "0.0.0.0" if allow_lan else "127.0.0.1"
        self._previews: dict[str, _Preview] = {}

    @property
    def lan_enabled(self) -> bool:
        return self._host == "0.0.0.0"

    def urls(self, port: int) -> list[str]:
        urls = [f"http://localhost:{port}/"]
        ip = _lan_ip() if self.lan_enabled else None
        if ip:
            urls.append(f"http://{ip}:{port}/ (red local)")
        return urls

    def start_static(self, nombre: str, directorio: Path, port: int | None = None) -> int:
        self.stop(nombre)
        handler = partial(_QuietHandler, directory=str(directorio))
        server = http.server.ThreadingHTTPServer((self._host, port or 0), handler)
        threading.Thread(target=server.serve_forever, daemon=True, name=f"preview-{nombre}").start()
        real_port = int(server.server_address[1])
        self._previews[nombre] = _Preview(port=real_port, directory=directorio, server=server)
        return real_port

    async def start_command(self, nombre: str, directorio: Path, comando: str, port: int, wait_seconds: float = 25) -> tuple[bool, str]:
        self.stop(nombre)
        args = shlex.split(comando, posix=False)
        if args and args[0].lower() in {"python", "python3", "py"}:
            args[0] = sys.executable
        elif args and shutil.which(args[0]) is not None:
            args[0] = shutil.which(args[0]) or args[0]
        env = _execution_environment()
        env.update({"PORT": str(port), "PYTHONUNBUFFERED": "1"})
        log_path = directorio / ".preview.log"
        log_file = log_path.open("wb")
        flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        try:
            process = subprocess.Popen(args, cwd=directorio, env=env, stdout=log_file, stderr=subprocess.STDOUT, creationflags=flags)
        finally:
            log_file.close()
        self._previews[nombre] = _Preview(port=port, directory=directorio, process=process, log_path=log_path)
        deadline = time.monotonic() + wait_seconds
        try:
            while time.monotonic() < deadline:
                if process.poll() is not None:
                    return False, self.read_log(nombre)
                if _port_open(port):
                    return True, ""
                await asyncio.sleep(0.5)
        except asyncio.CancelledError:
            self.stop(nombre)
            raise
        return False, self.read_log(nombre) or f"El servidor no abrió el puerto {port} en {wait_seconds:.0f}s."

    def read_log(self, nombre: str) -> str:
        preview = self._previews.get(nombre)
        if preview is None or preview.log_path is None or not preview.log_path.exists():
            return ""
        return preview.log_path.read_text(encoding="utf-8", errors="replace")[-3000:]

    def stop(self, nombre: str) -> bool:
        preview = self._previews.pop(nombre, None)
        if preview is None:
            return False
        if preview.server is not None:
            preview.server.shutdown()
            preview.server.server_close()
        if preview.process is not None and preview.process.poll() is None:
            # taskkill /T mata también los hijos (npm -> node, flask reloader...).
            subprocess.run(["taskkill", "/PID", str(preview.process.pid), "/T", "/F"], capture_output=True, check=False)
        return True

    def stop_all(self) -> None:
        for nombre in list(self._previews):
            self.stop(nombre)

    def active(self) -> dict[str, int]:
        return {nombre: p.port for nombre, p in self._previews.items()}


def _edge_path() -> Path | None:
    for ruta in _EDGE_PATHS:
        if ruta.exists():
            return ruta
    found = shutil.which("msedge")
    return Path(found) if found else None


def _execution_environment() -> dict[str, str]:
    allowed = {"PATH", "PATHEXT", "SYSTEMROOT", "COMSPEC", "TEMP", "TMP", "LOCALAPPDATA", "APPDATA", "USERPROFILE"}
    env = {key: value for key, value in os.environ.items() if key.upper() in allowed}
    env.update({"MPLBACKEND": "Agg", "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"})
    return env


async def capture_screenshot(url: str, destino: Path, width: int = 1280, height: int = 900) -> Path | None:
    """Captura `url` con Edge headless. Devuelve la ruta o `None` si no se pudo."""
    edge = _edge_path()
    if edge is None:
        return None
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.unlink(missing_ok=True)
    with tempfile.TemporaryDirectory(prefix="jarvis-edge-") as perfil:
        resultado = await run_subprocess(
            str(edge), "--headless=new", "--disable-gpu", "--hide-scrollbars", "--no-first-run",
            f"--user-data-dir={perfil}", f"--window-size={width},{height}",
            "--virtual-time-budget=4000", f"--screenshot={destino}", url,
            timeout_seconds=40,
        )
    if resultado.timed_out or not destino.exists():
        log.warning("No se pudo capturar %s: %s", url, resultado.stderr[-300:])
        return None
    return destino


class EjecutarCodigoTool(Tool):
    name = "ejecutar_codigo"
    description = (
        "Escribe y EJECUTA código (python, javascript o html) en un proyecto de JARVIS y devuelve "
        "la salida y los archivos generados (gráficos PNG, CSV, HTML...). Úsala para calcular, "
        "probar código, generar visualizaciones (matplotlib/plotly guardando a archivo) o crear "
        "páginas web. Para HTML guarda la página y la muestra con preview + captura. Varias "
        "llamadas con el mismo 'proyecto' comparten carpeta."
    )
    risk_level = RiskLevel.HIGH
    input_schema = {
        "type": "object",
        "properties": {
            "lenguaje": {"type": "string", "enum": ["python", "javascript", "html"]},
            "codigo": {"type": "string", "description": "Código completo del archivo."},
            "proyecto": {"type": "string", "description": "Nombre del proyecto (carpeta). Default 'proyecto'."},
            "archivo": {"type": "string", "description": "Nombre de archivo (default main.py / main.js / index.html)."},
            "timeout": {"type": "integer", "description": f"Segundos máximos (default {_DEFAULT_TIMEOUT}, máx {_MAX_TIMEOUT})."},
            "carpeta": {
                "type": "string",
                "description": (
                    "Opcional: carpeta EXISTENTE del workspace donde guardar y ejecutar el código "
                    "(para trabajar sobre los archivos de un proyecto del usuario: leer sus CSV, "
                    "importar sus módulos, generar resultados ahí). Si se omite, usa 'proyecto'."
                ),
            },
        },
        "required": ["lenguaje", "codigo"],
    }

    def __init__(self, workspace: Path, previews: PreviewManager) -> None:
        self._code = CodeWorkspace(workspace)
        self._previews = previews

    def _target(self, kwargs: dict[str, Any]) -> tuple[str, Path]:
        if kwargs.get("carpeta"):
            carpeta = self._code.folder(str(kwargs["carpeta"]))
            return _slug(carpeta.name), carpeta
        nombre = _slug(str(kwargs.get("proyecto") or "proyecto"))
        return nombre, self._code.project(nombre)

    def confirmation_details(self, parameters: dict[str, Any]) -> str:
        codigo = str(parameters.get("codigo", ""))
        vista = codigo if len(codigo) <= 1500 else codigo[:1500] + "\n[...]"
        return (
            "Ejecutará código con los permisos de Windows del usuario (sin aislamiento del sistema).\n"
            f"Lenguaje: {parameters.get('lenguaje')}\n"
            f"Carpeta: {parameters.get('carpeta') or self._code.root / _slug(str(parameters.get('proyecto') or 'proyecto'))}\n"
            f"Código:\n{vista}"
        )

    async def execute(self, **kwargs: Any) -> ToolResult:
        lenguaje = str(kwargs.get("lenguaje", "")).lower()
        if lenguaje not in _DEFAULT_FILES:
            return ToolResult(success=False, error="Lenguaje no soportado: usa python, javascript o html.")
        try:
            nombre, proyecto = self._target(kwargs)
        except ValueError as exc:
            return ToolResult(success=False, error=str(exc))
        archivo = (proyecto / Path(str(kwargs.get("archivo") or _DEFAULT_FILES[lenguaje])).name).resolve()
        if proyecto not in archivo.parents:
            return ToolResult(success=False, error="El archivo está fuera del proyecto.")
        archivo.write_text(str(kwargs.get("codigo", "")), encoding="utf-8")

        if lenguaje == "html":
            return await self._preview_html(nombre, proyecto, archivo)

        timeout = max(1, min(int(kwargs.get("timeout") or _DEFAULT_TIMEOUT), _MAX_TIMEOUT))
        antes = _snapshot(proyecto)
        if lenguaje == "python":
            args = (sys.executable, archivo.name)
        else:
            node = shutil.which("node")
            if node is None:
                return ToolResult(success=False, error="Node.js no está instalado.")
            args = (node, archivo.name)
        env = _execution_environment()
        resultado = await run_subprocess(*args, cwd=proyecto, timeout_seconds=timeout, env=env)
        generados = [p for p, mtime in _snapshot(proyecto).items() if p != archivo and antes.get(p) != mtime]

        partes = [f"Proyecto: {proyecto}", f"Archivo ejecutado: {archivo}"]
        if resultado.timed_out:
            partes.append(f"⏱ Superó el timeout de {timeout}s y se detuvo.")
        else:
            partes.append(f"Código de salida: {resultado.returncode}")
        if resultado.stdout.strip():
            partes.append("Salida:\n" + _truncate(resultado.stdout))
        if resultado.stderr.strip():
            partes.append("Errores:\n" + _truncate(resultado.stderr))
        if generados:
            partes.append("Archivos generados:\n" + "\n".join(str(p) for p in sorted(generados)))
        salida = "\n\n".join(partes)
        if resultado.timed_out or resultado.returncode != 0:
            return ToolResult(success=False, output=salida, error=salida)
        return ToolResult(success=True, output=salida)

    async def _preview_html(self, nombre: str, proyecto: Path, archivo: Path) -> ToolResult:
        port = self._previews.start_static(nombre, proyecto)
        url = f"http://localhost:{port}/{archivo.name}"
        captura = await capture_screenshot(url, proyecto / "_captura.png")
        partes = [f"Página guardada: {archivo}", "Preview activo:\n" + "\n".join(self._previews.urls(port))]
        if captura is not None:
            partes.append(f"Captura: {captura}")
        return ToolResult(success=True, output="\n\n".join(partes))


class MostrarPreviewTool(Tool):
    name = "mostrar_preview"
    description = (
        "Levanta un servidor para ver un proyecto de JARVIS en el navegador y devuelve la URL y "
        "una captura de pantalla. Sin 'comando' sirve los archivos estáticos (HTML/JS/CSS); con "
        "'comando' (ej. 'python app.py', 'npm run dev') arranca esa app en el puerto indicado "
        "(también disponible como variable de entorno PORT)."
    )
    risk_level = RiskLevel.LOW
    input_schema = {
        "type": "object",
        "properties": {
            "proyecto": {"type": "string", "description": "Nombre del proyecto."},
            "comando": {"type": "string", "description": "Comando para arrancar la app (opcional)."},
            "puerto": {"type": "integer", "description": "Puerto de la app (opcional; con comando default 8000)."},
            "ruta": {"type": "string", "description": "Ruta de la página a capturar, ej. '/dashboard' (opcional)."},
        },
        "required": ["proyecto"],
    }

    def __init__(self, workspace: Path, previews: PreviewManager) -> None:
        self._code = CodeWorkspace(workspace)
        self._previews = previews

    def risk_for(self, parameters: dict[str, Any]) -> RiskLevel:
        return RiskLevel.HIGH if str(parameters.get("comando") or "").strip() else RiskLevel.LOW

    def confirmation_details(self, parameters: dict[str, Any]) -> str:
        return (
            f"Proyecto: {self._code.root / _slug(str(parameters.get('proyecto') or 'proyecto'))}\n"
            f"Comando: {parameters.get('comando') or '(servidor estático)'}\n"
            f"Puerto: {parameters.get('puerto') or 'automático'}"
        )

    async def execute(self, **kwargs: Any) -> ToolResult:
        nombre = _slug(str(kwargs.get("proyecto") or "proyecto"))
        proyecto = self._code.project(nombre)
        comando = str(kwargs.get("comando") or "").strip()
        ruta = "/" + str(kwargs.get("ruta") or "").lstrip("/")
        if comando:
            # Si el comando ya fija un puerto ("... 8765", "--port 3000") hay
            # que esperar en ESE, no en el default.
            en_comando = re.search(r"(?:^|[\s=:])(\d{4,5})(?:\s|$)", comando)
            port = int(kwargs.get("puerto") or (en_comando.group(1) if en_comando else 8000))
            if _port_open(port):
                if en_comando or kwargs.get("puerto"):
                    return ToolResult(success=False, error=f"El puerto {port} ya está en uso. Usa otro puerto o detén el preview anterior.")
                port = _free_port()
            ok, detalle = await self._previews.start_command(nombre, proyecto, comando, port)
            if not ok:
                self._previews.stop(nombre)
                return ToolResult(success=False, error=f"La app no arrancó.\n{_truncate(detalle)}")
        else:
            port = self._previews.start_static(nombre, proyecto, int(kwargs["puerto"]) if kwargs.get("puerto") else None)
        captura = await capture_screenshot(f"http://localhost:{port}{ruta}", proyecto / "_captura.png")
        partes = [f"Preview de '{nombre}' activo:\n" + "\n".join(self._previews.urls(port))]
        partes.append(f"Captura: {captura}" if captura else "No se pudo generar la captura (¿Edge instalado?).")
        return ToolResult(success=True, output="\n\n".join(partes))


class DetenerPreviewTool(Tool):
    name = "detener_preview"
    description = "Detiene el servidor de preview de un proyecto (o todos si no se indica proyecto)."
    risk_level = RiskLevel.LOW
    input_schema = {
        "type": "object",
        "properties": {"proyecto": {"type": "string", "description": "Proyecto a detener (opcional)."}},
    }

    def __init__(self, previews: PreviewManager) -> None:
        self._previews = previews

    async def execute(self, **kwargs: Any) -> ToolResult:
        nombre = kwargs.get("proyecto")
        if not nombre:
            activos = list(self._previews.active())
            self._previews.stop_all()
            return ToolResult(success=True, output=f"Previews detenidos: {', '.join(activos) or 'ninguno'}.")
        detenido = self._previews.stop(_slug(str(nombre)))
        return ToolResult(success=True, output="Preview detenido." if detenido else "Ese proyecto no tenía preview activo.")


def build_code_tools(workspace: Path) -> tuple[Tool, ...]:
    previews = PreviewManager()
    return (
        EjecutarCodigoTool(workspace, previews),
        MostrarPreviewTool(workspace, previews),
        DetenerPreviewTool(previews),
    )
