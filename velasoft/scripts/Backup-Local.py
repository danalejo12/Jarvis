"""Create a consistent SQLite snapshot without overwriting an existing backup."""
import argparse
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path


def backup(source: Path, destination: Path) -> None:
    if not source.is_file():
        raise FileNotFoundError(f"No existe la base local: {source}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    # Reserve the destination atomically; the tool never replaces old backups.
    with destination.open("xb"):
        pass
    with closing(sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)) as origin:
        with closing(sqlite3.connect(destination)) as target:
            origin.backup(target)
            result = target.execute("PRAGMA integrity_check").fetchone()[0]
            if result != "ok":
                raise RuntimeError("El respaldo no pasó la verificación de integridad.")


if __name__ == "__main__":
    root = Path(__file__).resolve().parent.parent
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=root / "data" / "db.sqlite3")
    parser.add_argument("--destination", type=Path, default=root / "data" / "backups" / (datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ") + ".sqlite3"))
    arguments = parser.parse_args()
    backup(arguments.source, arguments.destination)
    print(f"Respaldo verificado: {arguments.destination}")
