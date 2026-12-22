from __future__ import annotations

import asyncio
import os
import shutil
import tempfile
import time
from pathlib import Path
from typing import Any

from app.interfaces.tool import RiskLevel, Tool, ToolResult
from app.security.file_policy import FileAccessPolicy
from app.security.secrets import SecretScanner

# Cuánto del archivo recién escrito se le devuelve al modelo para que lo verifique.
_WRITE_ECHO_CHARS = 1500


def _default_policy() -> FileAccessPolicy:
    # El directorio temporal se incluye para que integraciones y pruebas usen
    # archivos efimeros; no concede acceso a AppData fuera de esa raiz exacta.
    return FileAccessPolicy((Path.cwd(), Path(tempfile.gettempdir())))


class ReadFileTool(Tool):
    name = "leer_archivo"
    description = "Lee y devuelve el contenido de un archivo de texto."
    risk_level = RiskLevel.SAFE
    input_schema = {
        "type": "object",
        "properties": {"ruta": {"type": "string", "description": "Ruta del archivo a leer."}},
        "required": ["ruta"],
    }

    def __init__(self, policy: FileAccessPolicy | None = None, scanner: SecretScanner | None = None) -> None:
        self._policy = policy or _default_policy()
        self._scanner = scanner or SecretScanner()

    def confirmation_details(self, parameters: dict[str, Any]) -> str:
        return f"Archivo: {parameters.get('ruta', '')}\nOperacion: LEER"

    async def execute(self, **kwargs: Any) -> ToolResult:
        try:
            ruta = self._policy.resolve(kwargs["ruta"])
        except PermissionError as exc:
            return ToolResult(success=False, error=str(exc))
        if ruta.is_dir():
            # En Windows, abrir un directorio con open() lanza PermissionError
            # (no IsADirectoryError como en POSIX) — se valida antes de leer.
            return ToolResult(success=False, error=f"'{ruta}' es una carpeta, no un archivo.")
        try:
            contenido = await asyncio.to_thread(ruta.read_text, encoding="utf-8")
        except FileNotFoundError:
            return ToolResult(success=False, error=f"No existe el archivo '{ruta}'.")
        except UnicodeDecodeError:
            return ToolResult(success=False, error=f"'{ruta}' no es un archivo de texto legible.")
        if self._scanner.contains_secret(contenido):
            return ToolResult(
                success=False,
                error="El archivo contiene informacion potencialmente sensible y no se enviara a un proveedor de IA remoto.",
            )
        return ToolResult(success=True, output=contenido)


class WriteFileTool(Tool):
    name = "escribir_archivo"
    description = "Escribe texto en un archivo, creándolo si no existe o sobrescribiéndolo si sí."
    risk_level = RiskLevel.MEDIUM
    input_schema = {
        "type": "object",
        "properties": {
            "ruta": {"type": "string", "description": "Ruta del archivo a escribir."},
            "contenido": {"type": "string", "description": "Contenido de texto a escribir."},
        },
        "required": ["ruta", "contenido"],
    }

    def __init__(self, policy: FileAccessPolicy | None = None) -> None:
        self._policy = policy or _default_policy()

    def risk_for(self, parameters: dict[str, Any]) -> RiskLevel:
        try:
            return RiskLevel.HIGH if self._policy.resolve(parameters["ruta"]).exists() else RiskLevel.MEDIUM
        except (KeyError, PermissionError):
            return RiskLevel.HIGH

    def confirmation_details(self, parameters: dict[str, Any]) -> str:
        try:
            ruta = self._policy.resolve(parameters["ruta"])
            operation = "SOBRESCRIBIR" if ruta.exists() else "CREAR"
        except (KeyError, PermissionError):
            ruta, operation = parameters.get("ruta", ""), "RUTA NO AUTORIZADA"
        return f"Archivo: {ruta}\nOperacion: {operation}\nTamano: {len(str(parameters.get('contenido', '')))} caracteres"

    async def execute(self, **kwargs: Any) -> ToolResult:
        try:
            ruta = self._policy.resolve(kwargs["ruta"])
        except PermissionError as exc:
            return ToolResult(success=False, error=str(exc))
        contenido = kwargs["contenido"]
        try:
            await asyncio.to_thread(self._write, ruta, contenido)
        except OSError as exc:
            return ToolResult(success=False, error=str(exc))
        # Se relee el archivo y se devuelve lo escrito de verdad: así el modelo
        # compara contra lo que pidió el usuario en vez de afirmar de memoria
        # un contenido distinto al real (ej. escribir "eggs" y decir "huevos").
        escrito = await asyncio.to_thread(ruta.read_text, encoding="utf-8")
        vista = escrito if len(escrito) <= _WRITE_ECHO_CHARS else escrito[:_WRITE_ECHO_CHARS] + "\n[...]"
        return ToolResult(
            success=True,
            output=(
                f"Se escribieron {len(contenido)} caracteres en '{ruta}'. Contenido real del archivo:\n"
                f"{vista}\n"
                "Comprueba que coincide exactamente con lo que pidió el usuario; si no, corrígelo."
            ),
        )

    @staticmethod
    def _write(ruta: Path, contenido: str) -> None:
        ruta.parent.mkdir(parents=True, exist_ok=True)
        ruta.write_text(contenido, encoding="utf-8")


class DeleteFileTool(Tool):
    name = "borrar_archivo"
    description = "Elimina un archivo del sistema de forma permanente."
    risk_level = RiskLevel.HIGH
    input_schema = {
        "type": "object",
        "properties": {
            "ruta": {"type": "string", "description": "Ruta del archivo a eliminar."},
            "confirmar": {
                "type": "boolean",
                "description": "Debe ser true para confirmar la eliminación.",
            },
        },
        "required": ["ruta", "confirmar"],
    }

    def __init__(self, policy: FileAccessPolicy | None = None) -> None:
        self._policy = policy or _default_policy()

    def confirmation_details(self, parameters: dict[str, Any]) -> str:
        try:
            ruta = self._policy.resolve(parameters["ruta"])
        except (KeyError, PermissionError):
            ruta = parameters.get("ruta", "RUTA NO AUTORIZADA")
        return f"Archivo: {ruta}\nOperacion: ELIMINAR PERMANENTEMENTE"

    async def execute(self, **kwargs: Any) -> ToolResult:
        if not kwargs.get("confirmar"):
            return ToolResult(success=False, error="Debes pasar confirmar=true para eliminar un archivo.")
        try:
            ruta = self._policy.resolve(kwargs["ruta"])
        except PermissionError as exc:
            return ToolResult(success=False, error=str(exc))
        if not ruta.exists():
            return ToolResult(success=False, error=f"No existe el archivo '{ruta}'.")
        if ruta.is_dir():
            return ToolResult(success=False, error=f"'{ruta}' es una carpeta. Usa otra herramienta para eliminar carpetas.")
        try:
            await asyncio.to_thread(ruta.unlink)
        except OSError as exc:
            return ToolResult(success=False, error=str(exc))
        return ToolResult(success=True, output=f"Archivo eliminado: '{ruta}'.")


class CreateDirectoryTool(Tool):
    name = "crear_carpeta"
    description = "Crea una carpeta, incluyendo las carpetas padre que falten. No falla si ya existe."
    risk_level = RiskLevel.MEDIUM
    input_schema = {
        "type": "object",
        "properties": {"ruta": {"type": "string", "description": "Ruta de la carpeta a crear."}},
        "required": ["ruta"],
    }

    def __init__(self, policy: FileAccessPolicy | None = None) -> None:
        self._policy = policy or _default_policy()

    def confirmation_details(self, parameters: dict[str, Any]) -> str:
        try:
            ruta = self._policy.resolve(parameters["ruta"])
        except (KeyError, PermissionError):
            ruta = parameters.get("ruta", "RUTA NO AUTORIZADA")
        return f"Carpeta: {ruta}\nOperacion: CREAR"

    async def execute(self, **kwargs: Any) -> ToolResult:
        try:
            ruta = self._policy.resolve(kwargs["ruta"])
        except PermissionError as exc:
            return ToolResult(success=False, error=str(exc))
        if ruta.exists() and not ruta.is_dir():
            return ToolResult(success=False, error=f"'{ruta}' ya existe y no es una carpeta.")
        try:
            await asyncio.to_thread(ruta.mkdir, parents=True, exist_ok=True)
        except OSError as exc:
            return ToolResult(success=False, error=str(exc))
        return ToolResult(success=True, output=f"Carpeta lista: '{ruta}'.")


class DeleteDirectoryTool(Tool):
    name = "borrar_carpeta"
    description = "Elimina una carpeta y todo su contenido de forma permanente."
    risk_level = RiskLevel.HIGH
    input_schema = {
        "type": "object",
        "properties": {
            "ruta": {"type": "string", "description": "Ruta de la carpeta a eliminar."},
            "confirmar": {
                "type": "boolean",
                "description": "Debe ser true para confirmar la eliminación.",
            },
        },
        "required": ["ruta", "confirmar"],
    }

    def __init__(self, policy: FileAccessPolicy | None = None) -> None:
        self._policy = policy or _default_policy()

    def confirmation_details(self, parameters: dict[str, Any]) -> str:
        try:
            ruta = self._policy.resolve(parameters["ruta"])
        except (KeyError, PermissionError):
            ruta = parameters.get("ruta", "RUTA NO AUTORIZADA")
        return f"Carpeta: {ruta}\nOperacion: ELIMINAR PERMANENTEMENTE (con todo su contenido)"

    async def execute(self, **kwargs: Any) -> ToolResult:
        if not kwargs.get("confirmar"):
            return ToolResult(success=False, error="Debes pasar confirmar=true para eliminar una carpeta.")
        try:
            ruta = self._policy.resolve(kwargs["ruta"])
        except PermissionError as exc:
            return ToolResult(success=False, error=str(exc))
        if not ruta.exists():
            return ToolResult(success=False, error=f"No existe la carpeta '{ruta}'.")
        if not ruta.is_dir():
            return ToolResult(
                success=False, error=f"'{ruta}' es un archivo. Usa 'borrar_archivo' en vez de esta herramienta."
            )
        # Borrar una raiz permitida completa (el workspace, el vault) dejaria
        # a JARVIS sin donde operar — un pedido ambiguo ("limpia el proyecto")
        # no deberia poder arrasar con la raiz misma.
        if ruta in self._policy.allowed_roots:
            return ToolResult(success=False, error=f"'{ruta}' es una raíz permitida — no se puede eliminar completa.")
        try:
            await asyncio.to_thread(shutil.rmtree, ruta)
        except OSError as exc:
            return ToolResult(success=False, error=str(exc))
        return ToolResult(success=True, output=f"Carpeta eliminada: '{ruta}'.")


class MoveFileTool(Tool):
    name = "mover_archivo"
    description = "Mueve o renombra un archivo o carpeta."
    risk_level = RiskLevel.MEDIUM
    input_schema = {
        "type": "object",
        "properties": {
            "origen": {"type": "string", "description": "Ruta actual del archivo o carpeta."},
            "destino": {
                "type": "string",
                "description": "Ruta nueva, o carpeta existente donde moverlo conservando el nombre.",
            },
        },
        "required": ["origen", "destino"],
    }

    def __init__(self, policy: FileAccessPolicy | None = None) -> None:
        self._policy = policy or _default_policy()

    def _target(self, origen: Path, destino: Path) -> Path:
        return destino / origen.name if destino.is_dir() else destino

    def risk_for(self, parameters: dict[str, Any]) -> RiskLevel:
        try:
            origen = self._policy.resolve(parameters["origen"])
            destino = self._policy.resolve(parameters["destino"])
        except (KeyError, PermissionError):
            return RiskLevel.HIGH
        return RiskLevel.HIGH if self._target(origen, destino).exists() else RiskLevel.MEDIUM

    def confirmation_details(self, parameters: dict[str, Any]) -> str:
        try:
            origen = self._policy.resolve(parameters["origen"])
            destino = self._policy.resolve(parameters["destino"])
            operation = "SOBRESCRIBIR DESTINO" if self._target(origen, destino).exists() else "MOVER"
        except (KeyError, PermissionError):
            origen, destino, operation = parameters.get("origen", ""), parameters.get("destino", ""), "RUTA NO AUTORIZADA"
        return f"Origen: {origen}\nDestino: {destino}\nOperacion: {operation}"

    async def execute(self, **kwargs: Any) -> ToolResult:
        try:
            origen = self._policy.resolve(kwargs["origen"])
            destino = self._policy.resolve(kwargs["destino"])
        except PermissionError as exc:
            return ToolResult(success=False, error=str(exc))
        if not origen.exists():
            return ToolResult(success=False, error=f"No existe '{origen}'.")
        if origen in self._policy.allowed_roots:
            return ToolResult(success=False, error=f"'{origen}' es una raíz permitida — no se puede mover.")
        try:
            resultado = await asyncio.to_thread(shutil.move, str(origen), str(destino))
        except OSError as exc:
            return ToolResult(success=False, error=str(exc))
        return ToolResult(success=True, output=f"Movido a '{resultado}'.")


class ListDirectoryTool(Tool):
    name = "listar_carpeta"
    description = "Lista los archivos y subcarpetas dentro de una carpeta."
    risk_level = RiskLevel.SAFE
    input_schema = {
        "type": "object",
        "properties": {"ruta": {"type": "string", "description": "Ruta de la carpeta a listar."}},
        "required": ["ruta"],
    }

    def __init__(self, policy: FileAccessPolicy | None = None) -> None:
        self._policy = policy or _default_policy()

    async def execute(self, **kwargs: Any) -> ToolResult:
        try:
            ruta = self._policy.resolve(kwargs["ruta"])
        except PermissionError as exc:
            return ToolResult(success=False, error=str(exc))
        if not ruta.is_dir():
            return ToolResult(success=False, error=f"'{ruta}' no es una carpeta válida.")
        entradas = await asyncio.to_thread(self._list_entries, ruta)
        return ToolResult(success=True, output="\n".join(entradas) if entradas else "(carpeta vacía)")

    @staticmethod
    def _list_entries(ruta: Path) -> list[str]:
        return sorted(p.name + ("/" if p.is_dir() else "") for p in ruta.iterdir())


class FindFolderTool(Tool):
    name = "buscar_carpeta"
    description = (
        "Busca una carpeta por nombre (coincidencia parcial, sin distinguir "
        "mayúsculas) dentro de las carpetas permitidas y devuelve las rutas "
        "exactas donde aparece. Usala cuando el usuario nombra una carpeta "
        "sin darte su ruta completa."
    )
    risk_level = RiskLevel.SAFE
    input_schema = {
        "type": "object",
        "properties": {
            "nombre": {"type": "string", "description": "Nombre o parte del nombre de la carpeta a buscar."},
        },
        "required": ["nombre"],
    }

    # Cotas de seguridad: sin esto, un `FULL_DISK_ACCESS=true` con un disco
    # grande (o una unidad de red lenta) podría dejar la búsqueda corriendo
    # minutos enteros en vez de devolver algo útil en segundos.
    _MAX_RESULTS = 20
    _MAX_SECONDS = 15.0

    def __init__(self, policy: FileAccessPolicy | None = None) -> None:
        self._policy = policy or _default_policy()

    async def execute(self, **kwargs: Any) -> ToolResult:
        nombre = str(kwargs.get("nombre", "")).strip()
        if not nombre:
            return ToolResult(success=False, error="Debes indicar un nombre de carpeta a buscar.")
        encontradas = await asyncio.to_thread(self._buscar, nombre.lower())
        if not encontradas:
            return ToolResult(success=True, output=f"No se encontró ninguna carpeta que coincida con '{nombre}'.")
        return ToolResult(success=True, output="\n".join(str(p) for p in encontradas))

    def _buscar(self, nombre_lower: str) -> list[Path]:
        encontradas: list[Path] = []
        limite = time.monotonic() + self._MAX_SECONDS
        for raiz in self._orden_de_busqueda():
            if not raiz.is_dir():
                continue
            for dirpath, dirnames, _ in os.walk(raiz, topdown=True):
                # Poda: nunca bajar a una rama sensible (System32, AppData,
                # .ssh, Program Files) — mismo criterio que
                # `FileAccessPolicy.resolve()`, así la búsqueda nunca ofrece
                # una ruta que después el resto de las tools rechazaría.
                dirnames[:] = [d for d in dirnames if not FileAccessPolicy.is_sensitive_dirname(d)]
                for d in dirnames:
                    if nombre_lower in d.lower():
                        encontradas.append(Path(dirpath) / d)
                        if len(encontradas) >= self._MAX_RESULTS:
                            return encontradas
                if time.monotonic() >= limite:
                    return encontradas
        return encontradas

    def _orden_de_busqueda(self) -> list[Path]:
        """La carpeta personal del usuario primero: en `full_disk()` las
        raíces permitidas son unidades enteras, y casi cualquier carpeta que
        alguien nombre sin darte la ruta vive bajo su perfil, no bajo
        Windows/Archivos de programa — buscar ahí primero evita recorrer el
        disco entero antes de encontrar algo obvio."""
        raices = list(self._policy.allowed_roots)
        home = Path.home()
        orden = [home] if home.is_dir() and any(_is_relative_to(home, r) for r in raices) else []
        orden += [r for r in raices if r not in orden]
        return orden


def _is_relative_to(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False
