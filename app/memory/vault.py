from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

import yaml
from app.security.secrets import SecretScanner

# Categorías fijadas en la Fase 1 (estructura de carpetas de JARVIS_VAULT/).
CATEGORIES = (
    "Automatizaciones",
    "Conocimiento",
    "Conversaciones",
    "Empresa",
    "Ideas",
    "Preferencias",
    "Programacion",
    "Proyectos",
    "Sistema",
    "Tareas",
    "Usuario",
)

# Categorías que se cargan automáticamente como contexto al arrancar
# (ver `ObsidianVault.load_user_context`) — lo que JARVIS "sabe" del usuario
# sin tener que buscarlo explícitamente.
_CONTEXT_CATEGORIES = ("Usuario", "Preferencias")

_FRONTMATTER_PATTERN = re.compile(r"\A---\r?\n(.*?)\r?\n---\r?\n?(.*)", re.DOTALL)
_INVALID_FILENAME_CHARS = '<>:"/\\|?*'


def slugify(title: str) -> str:
    """Convierte un título en nombre de archivo seguro para Windows.

    Preserva espacios y acentos (Obsidian los muestra bien) — solo quita
    caracteres inválidos en el sistema de archivos.
    """
    limpio = "".join(c for c in title if c not in _INVALID_FILENAME_CHARS).strip()
    return limpio or "nota-sin-titulo"


@dataclass(frozen=True)
class Note:
    category: str
    title: str
    content: str
    metadata: dict[str, Any] = field(default_factory=dict)


class ObsidianVault:
    """Lectura, escritura y búsqueda de notas en el vault de Obsidian de
    JARVIS (`JARVIS_VAULT/`). Cada nota es un archivo Markdown con
    frontmatter YAML, organizado por categoría (carpeta)."""

    def __init__(self, vault_path: Path) -> None:
        self._vault_path = vault_path

    def note_path(self, category: str, title: str) -> Path:
        self._validate_category(category)
        root = self._vault_path.resolve()
        path = (root / category / f"{slugify(title)}.md").resolve()
        if not path.is_relative_to(root):
            raise ValueError("La nota está fuera del vault (enlace no permitido).")
        return path

    def delete_note(self, category: str, title: str) -> bool:
        path = self.note_path(category, title)
        if not path.is_file():
            return False
        path.unlink()
        return True

    def save_note(
        self, category: str, title: str, content: str, extra_metadata: dict[str, Any] | None = None
    ) -> Path:
        self._validate_category(category)
        ruta = self.note_path(category, title)
        carpeta = ruta.parent
        carpeta.mkdir(parents=True, exist_ok=True)

        existente = self._parse(ruta) if ruta.exists() else None
        metadata: dict[str, Any] = dict(existente.metadata) if existente else {
            "tipo": category.lower(),
            "creado": date.today().isoformat(),
        }
        metadata["actualizado"] = date.today().isoformat()
        if extra_metadata:
            metadata.update(extra_metadata)

        cuerpo = content if content.lstrip().startswith("#") else f"# {title}\n\n{content}"
        ruta.write_text(self._render(metadata, cuerpo), encoding="utf-8")
        return ruta

    def read_note(self, category: str, title: str) -> Note | None:
        self._validate_category(category)
        ruta = self.note_path(category, title)
        if not ruta.exists():
            return None
        return self._parse(ruta)

    def list_notes(self, category: str | None = None) -> list[str]:
        categorias = [category] if category else list(CATEGORIES)
        if category:
            self._validate_category(category)

        notas: list[str] = []
        for cat in categorias:
            carpeta = self._vault_path / cat
            if not carpeta.is_dir():
                continue
            notas.extend(f"{cat}/{ruta.stem}" for ruta in sorted(carpeta.glob("*.md")))
        return notas

    def search_notes(self, query: str) -> list[Note]:
        query_lower = query.lower()
        resultados: list[Note] = []
        for cat in CATEGORIES:
            carpeta = self._vault_path / cat
            if not carpeta.is_dir():
                continue
            for ruta in sorted(carpeta.glob("*.md")):
                nota = self._parse(ruta)
                if nota.metadata.get("jarvis_telemetry"):
                    continue
                texto_buscable = f"{nota.title}\n{nota.content}".lower()
                if query_lower in texto_buscable:
                    resultados.append(nota)
        return resultados

    def load_user_context(self) -> str:
        """Concatena notas de contexto del usuario para el prompt inicial.

        Solo incluye contenido no sensible desde `Usuario/` y `Preferencias/`.
        Si no hay notas o todas contienen secretos, devuelve una cadena vacía.
        """
        bloques: list[str] = []
        scanner = SecretScanner()
        for cat in _CONTEXT_CATEGORIES:
            for nombre in self.list_notes(cat):
                _, titulo = nombre.split("/", 1)
                nota = self.read_note(cat, titulo)
                if nota is not None and not scanner.contains_secret(nota.content):
                    bloques.append(f"### {nota.category}/{nota.title}\n{nota.content}")
        return "\n\n".join(bloques)

    def _validate_category(self, category: str) -> None:
        if category not in CATEGORIES:
            raise ValueError(
                f"Categoría inválida: '{category}'. Debe ser una de: {', '.join(CATEGORIES)}"
            )

    def _parse(self, ruta: Path) -> Note:
        if not ruta.resolve().is_relative_to(self._vault_path.resolve()):
            raise ValueError("La nota está fuera del vault (enlace no permitido).")
        texto = ruta.read_text(encoding="utf-8")
        match = _FRONTMATTER_PATTERN.match(texto)
        if match:
            metadata = yaml.safe_load(match.group(1)) or {}
            cuerpo = match.group(2)
        else:
            metadata = {}
            cuerpo = texto
        return Note(
            category=ruta.parent.name,
            title=ruta.stem,
            content=cuerpo.strip(),
            metadata=metadata,
        )

    @staticmethod
    def _render(metadata: dict[str, Any], body: str) -> str:
        frontmatter = yaml.safe_dump(metadata, allow_unicode=True, sort_keys=False).strip()
        return f"---\n{frontmatter}\n---\n\n{body.strip()}\n"
