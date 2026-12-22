from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

import psutil

if TYPE_CHECKING:
    from app.core.config import Settings


class FileAccessPolicy:
    """Allow-list canonical de rutas que las tools de archivo pueden tocar."""

    _SENSITIVE_NAMES = {".env", "id_rsa", "id_ed25519", "credentials", "credentials.json",
                        "google_token.json", "outlook_token.json"}
    _SENSITIVE_PARTS = {".ssh", ".credentials", "appdata", "system32", "program files", "program files (x86)"}

    def __init__(self, allowed_roots: tuple[Path, ...], *, protected_paths: tuple[Path, ...] = ()) -> None:
        if not allowed_roots:
            raise ValueError("FileAccessPolicy requiere al menos un directorio permitido.")
        self._roots = tuple(root.expanduser().resolve() for root in allowed_roots)
        self._protected = tuple(path.expanduser().resolve() for path in protected_paths)

    def protecting(self, *paths: Path) -> "FileAccessPolicy":
        return FileAccessPolicy(self._roots, protected_paths=self._protected + tuple(paths))

    @classmethod
    def full_disk(cls) -> "FileAccessPolicy":
        """Sin sandbox: cada unidad local montada es una raíz permitida (ver
        `Settings.full_disk_access`, pedido explícito para no tener que
        escribir rutas exactas). `resolve()` sigue bloqueando `.ssh`,
        System32, Program Files, AppData y credenciales SIEMPRE, incluso
        acá — ver el chequeo de `_SENSITIVE_PARTS`, que ya no depende de si
        la ruta está o no en una raíz permitida."""
        return cls(_local_drive_roots())

    @classmethod
    def from_settings(cls, settings: "Settings") -> "FileAccessPolicy":
        """Punto único de construcción para las 4 tools/paneles que arman
        esta política a partir de `Settings` (main.py, `JarvisWindow`) — así
        `full_disk_access` se respeta en todos lados con un solo `if`, no
        cuatro copias que se puedan desincronizar."""
        policy = cls.full_disk() if settings.full_disk_access else cls(
            (settings.workspace_path, settings.obsidian_vault_path, *settings.documents_allowed_paths))
        sensitive = tuple(path for path in (getattr(settings, "google_credentials_path", None),
                                           getattr(settings, "google_token_path", None)) if path is not None)
        return policy.protecting(*sensitive)

    @property
    def allowed_roots(self) -> tuple[Path, ...]:
        return self._roots

    @classmethod
    def is_sensitive_dirname(cls, name: str) -> bool:
        """Para recorridos (`os.walk`) que quieran podar una rama sensible
        SIN bajar a listarla siquiera — ver `FindFolderTool`. Usa la misma
        lista que `resolve()`, así ninguna de las dos queda desincronizada."""
        return name.lower() in cls._SENSITIVE_PARTS

    def resolve(self, raw_path: str) -> Path:
        path = Path(raw_path).expanduser()
        # resolve(strict=False) normaliza '..' y sigue enlaces existentes.
        resolved = path.resolve(strict=False)
        if any(resolved == protected or resolved.is_relative_to(protected) for protected in self._protected):
            raise PermissionError("La ruta solicitada pertenece a credenciales de integración.")
        if resolved.name.lower() in self._SENSITIVE_NAMES:
            raise PermissionError("La ruta solicitada pertenece a una ubicacion sensible.")
        root = next((r for r in self._roots if _is_relative_to(resolved, r)), None)
        if root is None:
            raise PermissionError("La ruta solicitada esta fuera de los directorios permitidos.")
        # Se chequea contra la parte RELATIVA a la raíz permitida, no contra
        # la ruta absoluta: así una raíz que en sí misma vive bajo "Program
        # Files" (ej. instalación empaquetada) sigue funcionando, pero un
        # ".ssh"/"AppData"/"System32" que aparezca POR DEBAJO de la raíz
        # (relevante sobre todo en `full_disk()`, donde la raíz es la unidad
        # entera) se bloquea siempre — nunca queda a merced de si la ruta ya
        # estaba "permitida".
        relativa = resolved.relative_to(root)
        lowered = [part.lower() for part in resolved.parts]
        if any(lowered[i:i + 2] == ["whatsapp", "auth"] for i in range(len(lowered) - 1)):
            raise PermissionError("La sesión de WhatsApp es una ubicación sensible.")
        if any(part.lower() in self._SENSITIVE_PARTS for part in relativa.parts):
            raise PermissionError("La ruta solicitada pertenece a una ubicacion sensible.")
        return resolved


def _is_relative_to(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def _local_drive_roots() -> tuple[Path, ...]:
    """Unidades locales montadas con sistema de archivos real — se excluye
    una unidad óptica sin medio o una unidad de red caída, para que
    `resolve()` nunca dependa de un dispositivo que no responde."""
    montajes = tuple(
        Path(particion.mountpoint)
        for particion in psutil.disk_partitions(all=False)
        if particion.mountpoint
    )
    return montajes or (Path(Path.cwd().anchor),)
