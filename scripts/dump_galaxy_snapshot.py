"""Vuelca un snapshot de la Knowledge Galaxy a stdout, en JSON.

Sirve para dos cosas: alimentar `scripts/verify_galaxy_render.js` y depurar
qué está viendo realmente la vista sin abrir la GUI.

Uso:
    python scripts/dump_galaxy_snapshot.py                  # base configurada
    python scripts/dump_galaxy_snapshot.py --demo           # grafo de ejemplo
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.database.db import init_db  # noqa: E402
from app.knowledge.extraction import RuleBasedExtractor  # noqa: E402
from app.knowledge.galaxy import GalaxyBuilder  # noqa: E402
from app.knowledge.ingestion import IngestionPipeline  # noqa: E402
from app.knowledge.schema import EntityType  # noqa: E402
from app.knowledge.store import KnowledgeStore  # noqa: E402
from app.knowledge.vectors import VectorStore  # noqa: E402

_DEMO_DOCS = {
    "arquitectura.md": (
        "# Arquitectura de JARVIS\n\n"
        "JARVIS usa Python y SQLite para el grafo de conocimiento.\n\n"
        "## Seguridad\n\n"
        "Toda tool pasa por PermissionManager. JARVIS requiere Docker.\n\n"
        "## Memoria\n\n"
        "Se decidió usar SQLite en vez de Neo4j.\n"
    ),
    "intersoft.md": (
        "# InterSoft\n\n"
        "InterSoft usa Django y PostgreSQL. InterSoft depende de Redis.\n"
    ),
}


def _demo_snapshot() -> dict:
    """Grafo de ejemplo en una base temporal — no toca la base real."""
    tmp = Path(tempfile.mkdtemp())
    db = tmp / "demo.db"
    init_db(db)

    docs = tmp / "docs"
    docs.mkdir()
    for nombre, contenido in _DEMO_DOCS.items():
        (docs / nombre).write_text(contenido, encoding="utf-8")

    store = KnowledgeStore(db)
    IngestionPipeline(
        VectorStore(db),
        store,
        extractor=RuleBasedExtractor(
            extra_entities={"JARVIS": EntityType.PROJECT, "InterSoft": EntityType.PROJECT}
        ),
    ).ingest_directory(docs)
    return GalaxyBuilder(store).build().to_dict()


def _real_snapshot() -> dict:
    from app.core.config import load_settings

    settings = load_settings()
    init_db(settings.database_path)
    return GalaxyBuilder(KnowledgeStore(settings.database_path)).build().to_dict()


def main() -> None:
    snapshot = _demo_snapshot() if "--demo" in sys.argv else _real_snapshot()
    json.dump(snapshot, sys.stdout, ensure_ascii=False)
    print()


if __name__ == "__main__":
    main()
