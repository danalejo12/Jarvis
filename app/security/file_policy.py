from __future__ import annotations

from pathlib import Path


class FileAccessPolicy:
    """Allow-list canonical de rutas que las tools de archivo pueden tocar."""

    _SENSITIVE_NAMES = {".env", "id_rsa", "id_ed25519", "credentials", "credentials.json"}
    _SENSITIVE_PARTS = {".ssh", "appdata", "system32", "program files", "program files (x86)"}

    def __init__(self, allowed_roots: tuple[Path, ...]) -> None:
        if not allowed_roots:
            raise ValueError("FileAccessPolicy requiere al menos un directorio permitido.")
        self._roots = tuple(root.expanduser().resolve() for root in allowed_roots)

    @property
    def allowed_roots(self) -> tuple[Path, ...]:
        return self._roots

    def resolve(self, raw_path: str) -> Path:
        path = Path(raw_path).expanduser()
        # resolve(strict=False) normaliza '..' y sigue enlaces existentes.
        resolved = path.resolve(strict=False)
        if resolved.name.lower() in self._SENSITIVE_NAMES:
            raise PermissionError("La ruta solicitada pertenece a una ubicacion sensible.")
        is_allowed = any(_is_relative_to(resolved, root) for root in self._roots)
        if any(part.lower() in self._SENSITIVE_PARTS for part in resolved.parts) and not is_allowed:
            raise PermissionError("La ruta solicitada pertenece a una ubicacion sensible.")
        if not is_allowed:
            raise PermissionError("La ruta solicitada esta fuera de los directorios permitidos.")
        return resolved


def _is_relative_to(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False
