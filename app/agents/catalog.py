from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import yaml

from app.core.logging_setup import get_logger

log = get_logger("agents")

_FRONTMATTER = re.compile(r"^---\s*\n(.*?)\n---\s*\n?(.*)$", re.DOTALL)
_WORD = re.compile(r"[a-záéíóúñü0-9]+", re.IGNORECASE)

# Tools de un especialista del catálogo: leer e investigar, nada más. Los
# prompts vienen de archivos descargados (terceros), así que no reciben
# comandos, escritura de archivos, correo, clics ni procesos. Aun estas
# pasan por el PermissionManager de la sesión como cualquier otra.
SPECIALIST_TOOLS = frozenset(
    {
        "buscar_web",
        "fetch_url",
        "investigar",
        "consultar_memoria",
        "explorar_grafo",
        "ver_fuentes",
        "buscar_notas",
        "leer_nota",
        "listar_notas",
        "leer_archivo",
        "listar_carpeta",
    }
)


@dataclass(frozen=True)
class CatalogAgent:
    id: str
    description: str
    prompt: str


class AgentCatalog:
    """Especialistas definidos como archivos Markdown con frontmatter
    (`name`, `description`) y el prompt de sistema en el cuerpo — el formato
    de los agentes de Claude Code (`~/.claude/agents/*.md`). Se leen del
    disco en cada consulta (son ~200 archivos chicos): agregar o borrar uno
    no requiere reiniciar JARVIS.

    Un archivo mal formado se ignora (y se registra), no rompe al resto.
    """

    def __init__(self, directory: Path) -> None:
        self._directory = directory

    def load(self) -> dict[str, CatalogAgent]:
        if not self._directory.is_dir():
            return {}
        agentes: dict[str, CatalogAgent] = {}
        for ruta in sorted(self._directory.glob("*.md")):
            agente = _parse(ruta)
            if agente is not None:
                agentes[agente.id] = agente
        return agentes

    def get(self, agent_id: str) -> CatalogAgent | None:
        return self.load().get(agent_id.strip().lower())

    def search(self, query: str, limit: int = 8) -> list[CatalogAgent]:
        """Ranking por palabras en común con el id (pesa triple) y la
        descripción. Sin palabras en común, no aparece."""
        palabras = {w for w in _WORD.findall(query.lower()) if len(w) > 2}
        if not palabras:
            return []
        puntuados = []
        for agente in self.load().values():
            en_id = palabras & set(agente.id.split("-"))
            en_desc = palabras & set(_WORD.findall(agente.description.lower()))
            puntaje = 3 * len(en_id) + len(en_desc)
            if puntaje:
                puntuados.append((puntaje, agente.id, agente))
        puntuados.sort(key=lambda p: (-p[0], p[1]))
        return [agente for _, _, agente in puntuados[:limit]]


def _parse(ruta: Path) -> CatalogAgent | None:
    try:
        texto = ruta.read_text(encoding="utf-8")
    except OSError as exc:
        log.warning("No se pudo leer el agente %s: %s", ruta.name, exc)
        return None
    match = _FRONTMATTER.match(texto)
    if match is None:
        log.warning("Agente %s sin frontmatter — se ignora.", ruta.name)
        return None
    try:
        meta = yaml.safe_load(match.group(1)) or {}
    except yaml.YAMLError as exc:
        log.warning("Agente %s con frontmatter inválido — se ignora: %s", ruta.name, exc)
        return None
    if not isinstance(meta, dict):
        log.warning("Agente %s con frontmatter inválido — se ignora.", ruta.name)
        return None
    agent_id = str(meta.get("name") or ruta.stem).strip().lower()
    descripcion = str(meta.get("description") or "").strip()
    prompt = match.group(2).strip()
    if not descripcion or not prompt:
        log.warning("Agente %s sin descripción o sin prompt — se ignora.", ruta.name)
        return None
    return CatalogAgent(id=agent_id, description=descripcion, prompt=prompt)
