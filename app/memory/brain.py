"""Visible, local evidence of memory retrieval and tool execution in Obsidian."""
from __future__ import annotations

import hashlib
import os
import tempfile
import threading
import json
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from app.memory.vault import CATEGORIES, ObsidianVault
from app.security.secrets import SecretScanner


class ObsidianBrain:
    """Stores telemetry, not hidden reasoning, message bodies or credentials.

    Files live below Sistema/Cerebro and are excluded from retrieval. This
    avoids teaching the agent its own reports as if they were user facts.
    Multiple cores sharing a vault serialize writes through a shared lock.
    """

    _locks: dict[Path, threading.RLock] = {}
    _locks_guard = threading.Lock()

    def __init__(self, vault: ObsidianVault, timezone: str = "America/Bogota") -> None:
        self.vault = vault
        self.root = vault._vault_path.resolve()
        self.zone = ZoneInfo(timezone)
        with self._locks_guard:
            self._lock = self._locks.setdefault(self.root, threading.RLock())

    @property
    def dashboard_path(self) -> Path:
        return self.root / "Sistema" / "Cerebro" / "Inicio.md"

    @property
    def uri(self) -> str:
        return "obsidian://open?" + urlencode({"path": str(self.dashboard_path)})

    def registered_in_obsidian(self) -> bool | None:
        appdata = os.getenv("APPDATA")
        if os.name != "nt" or not appdata:
            return None
        config = Path(appdata) / "obsidian" / "obsidian.json"
        try:
            vaults = json.loads(config.read_text("utf-8")).get("vaults", {})
            return any(Path(item.get("path", "")).resolve() == self.root
                       for item in vaults.values() if isinstance(item, dict))
        except (OSError, ValueError, AttributeError):
            return False

    def register_in_obsidian(self) -> bool:
        """Registra el vault de JARVIS en la lista de vaults de Obsidian
        (`%APPDATA%/obsidian/obsidian.json`) para que el panel y el grafo se
        vean sin "Abrir carpeta como vault" manual. Guarda una copia
        `obsidian.json.bak-jarvis` antes de modificar. Devuelve True si quedó
        registrado. Obsidian debe reiniciarse para mostrar el vault nuevo."""
        appdata = os.getenv("APPDATA")
        if os.name != "nt" or not appdata:
            return False
        if self.registered_in_obsidian():
            return True
        config = Path(appdata) / "obsidian" / "obsidian.json"
        try:
            data = json.loads(config.read_text("utf-8")) if config.exists() else {}
            if config.exists():
                backup = config.with_name("obsidian.json.bak-jarvis")
                if not backup.exists():
                    backup.write_text(config.read_text("utf-8"), encoding="utf-8")
            vaults = data.setdefault("vaults", {})
            vault_id = hashlib.sha256(str(self.root).encode("utf-8")).hexdigest()[:16]
            vaults[vault_id] = {"path": str(self.root), "ts": int(datetime.now().timestamp() * 1000)}
            config.parent.mkdir(parents=True, exist_ok=True)
            config.write_text(json.dumps(data), encoding="utf-8")
        except (OSError, ValueError, AttributeError):
            return False
        (self.root / ".obsidian").mkdir(exist_ok=True)
        return bool(self.registered_in_obsidian())

    @property
    def vault_uri(self) -> str:
        """Abre el vault por nombre y el panel por ruta relativa (más robusto
        que `path=` absoluto, que falla si el vault no está activo)."""
        return "obsidian://open?" + urlencode({"vault": self.root.name, "file": "Sistema/Cerebro/Inicio"})

    def _safe_path(self, path: Path) -> Path:
        resolved = path.resolve()
        if not resolved.is_relative_to(self.root):
            raise PermissionError("El cerebro no puede escribir fuera del vault.")
        return resolved

    def _write(self, path: Path, text: str) -> None:
        path = self._safe_path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                         delete=False, suffix=".tmp") as stream:
            temporary = Path(stream.name)
            stream.write(text)
        try:
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)

    def refresh(self) -> dict[str, Any]:
        with self._lock:
            counts: dict[str, int] = {}
            lines = ["# Cerebro de JARVIS", "", "Memoria real y actividad verificable.", "",
                     "Este panel muestra notas, fuentes recuperadas y resultados de herramientas. "
                     "No muestra razonamiento privado del modelo ni demuestra que una respuesta sea correcta.", "",
                     "## Memoria persistente", ""]
            if self.registered_in_obsidian() is False:
                lines[4:4] = ["Para ver este panel en Obsidian, usa **Abrir carpeta como vault** "
                              f"y selecciona `{self.root}`. Después abre `Sistema/Cerebro/Inicio.md`.", ""]
            for category in CATEGORIES:
                notes = self.vault.list_notes(category)
                counts[category] = len(notes)
                lines.append(f"### {category} ({len(notes)})")
                lines.extend(f"- [[{note}]]" for note in notes[:60])
                if len(notes) > 60:
                    lines.append(f"- {len(notes) - 60} notas adicionales en la carpeta.")
                lines.append("")
            activity_dir = self._safe_path(self.root / "Sistema" / "Cerebro")
            activity = sorted(activity_dir.glob("Actividad-*.md"), reverse=True)[:30]
            lines.extend(["## Actividad", ""])
            lines.extend(f"- [[Sistema/Cerebro/{path.stem}]]" for path in activity)
            if not activity:
                lines.append("Todavía no se registraron recuperaciones ni acciones.")
            self._write(self.dashboard_path, "\n".join(lines) + "\n")
            return {"vault": str(self.root), "panel": str(self.dashboard_path),
                    "obsidian_uri": self.uri, "notas": counts,
                    "vault_registrado_en_obsidian": self.registered_in_obsidian(),
                    "actividad": [str(p) for p in activity]}

    def _record(self, lines: list[str]) -> None:
        with self._lock:
            now = datetime.now(self.zone)
            path = self._safe_path(self.root / "Sistema" / "Cerebro" / f"Actividad-{now:%Y-%m-%d}.md")
            previous = path.read_text(encoding="utf-8") if path.exists() else f"# Actividad {now:%Y-%m-%d}\n"
            # Keep the live page bounded; full tool auditing remains in SQLite.
            if len(previous) > 200_000:
                previous = f"# Actividad {now:%Y-%m-%d}\n\nRegistros recientes (auditoría completa en SQLite).\n" + previous[-150_000:]
            self._write(path, previous + f"\n## {now:%H:%M:%S} {now.tzname()}\n" + "\n".join(lines) + "\n")
            self.refresh()

    def record_retrieval(self, query: str, evidence_set: Any) -> None:
        fingerprint = hashlib.sha256(query.encode("utf-8")).hexdigest()[:16]
        lines = [f"Consulta de memoria: `{fingerprint}` (texto privado omitido).",
                 f"Evidencias recuperadas: {len(evidence_set.evidences)}.",
                 f"Búsqueda vectorial disponible: {'sí' if evidence_set.vector_search_available else 'no'}."]
        for evidence in evidence_set.evidences:
            source = evidence.provenance
            # Never place arbitrary source text into Markdown or telemetry.
            locator = str(source.locator)
            if source.type.value == "vault_note" and locator in self.vault.list_notes():
                lines.append(f"- Fuente: [[{locator}]]; vía `{evidence.lane.value}`.")
            else:
                source_id = hashlib.sha256(locator.encode("utf-8")).hexdigest()[:16]
                lines.append(f"- Fuente `{source_id}`; tipo `{source.type.value}`; vía `{evidence.lane.value}`.")
        self._record(lines)

    def record_action(self, name: str, result: Any) -> None:
        safe_name = "".join(c for c in name if c.isalnum() or c in "_-.")[:100]
        status = "éxito" if result.success else "falló o no se autorizó"
        self._record([f"Herramienta: `{safe_name}`.", f"Resultado: **{status}**.",
                      "Parámetros y contenido omitidos; el detalle autorizado está en la auditoría local."])

    def load_personal_context(self, limit: int = 6000) -> tuple[str, list[str]]:
        blocks, sources = [], []
        remaining = limit
        for category in ("Usuario", "Preferencias"):
            for locator in self.vault.list_notes(category):
                note = self.vault.read_note(category, locator.split("/", 1)[1])
                if note is None or SecretScanner().contains_secret(note.content):
                    continue
                block = f"### {locator}\n{note.content}"[:remaining]
                if not block:
                    break
                blocks.append(block)
                sources.append(locator)
                remaining -= len(block) + 2
                if remaining <= 0:
                    break
            if remaining <= 0:
                break
        return "\n\n".join(blocks), sources

    def record_personal_context(self, sources: list[str]) -> None:
        notes = set(self.vault.list_notes())
        self._record([f"Memoria personal consultada: {len(sources)} notas."] +
                     [f"- [[{locator}]]" for locator in sources if locator in notes])
