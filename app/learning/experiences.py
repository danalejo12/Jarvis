"""Experience metadata in the existing SQLite; never auto-verify model output."""
from __future__ import annotations

import hashlib
import json
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.database.db import connect, init_db
from app.learning.validation import validate_text, validate_training_text


class ExperienceStore:
    """Only trusted application/operator code may call verify().

    This API is deliberately absent from the LLM tool registry. Training
    consent is independent of verification; edits revoke both.
    """

    def __init__(self, database_path: Path, *, max_records: int = 10000) -> None:
        self.database_path = database_path
        self.max_records = max_records
        init_db(database_path)

    def record(self, prompt: str, response: str, *, model: str, category: str = "episodic") -> str:
        validate_text(prompt, response, model, category)
        fingerprint = hashlib.sha256(json.dumps([prompt.strip(), response.strip(), model],
                                               ensure_ascii=False).encode()).hexdigest()
        with connect(self.database_path) as conn:
            old = conn.execute("SELECT id FROM learning_experiences WHERE fingerprint=?", (fingerprint,)).fetchone()
            if old:
                return old["id"]
            if conn.execute("SELECT COUNT(*) FROM learning_experiences").fetchone()[0] >= self.max_records:
                raise ValueError("Límite de experiencias alcanzado; exporta o elimina registros.")
            key = uuid.uuid4().hex
            conn.execute("INSERT INTO learning_experiences "
                         "(id,created_at,prompt,response,model,category,fingerprint) VALUES (?,?,?,?,?,?,?)",
                         (key, datetime.now(timezone.utc).isoformat(), prompt, response, model, category, fingerprint))
            conn.commit()
        return key

    def get(self, key: str) -> dict[str, Any]:
        with connect(self.database_path) as conn:
            row = conn.execute("SELECT * FROM learning_experiences WHERE id=?", (key,)).fetchone()
        if row is None:
            raise KeyError(key)
        return dict(row)

    def verify(self, key: str, *, evidence: str, verifier: str, training_allowed: bool = False) -> None:
        if verifier not in {"user", "test", "external"}:
            raise ValueError("La verificación debe ser independiente del modelo.")
        validate_text(evidence)
        self.get(key)
        with connect(self.database_path) as conn:
            conn.execute("UPDATE learning_experiences SET verified=1,evidence=?,verifier=?,"
                         "training_allowed=?,verified_at=? WHERE id=?",
                         (evidence, verifier, int(training_allowed), datetime.now(timezone.utc).isoformat(), key))
            conn.commit()

    def update(self, key: str, *, response: str) -> None:
        validate_text(response)
        row = self.get(key)
        fingerprint = hashlib.sha256(json.dumps([row["prompt"].strip(), response.strip(), row["model"]],
                                               ensure_ascii=False).encode()).hexdigest()
        with connect(self.database_path) as conn:
            conn.execute("UPDATE learning_experiences SET response=?,fingerprint=?,verified=0,"
                         "training_allowed=0,evidence='',verifier='',verified_at=NULL WHERE id=?",
                         (response, fingerprint, key))
            conn.commit()

    def delete(self, key: str) -> None:
        with connect(self.database_path) as conn:
            conn.execute("DELETE FROM learning_experiences WHERE id=?", (key,))
            conn.commit()

    def search(self, query: str, *, verified_only: bool = True, limit: int = 5) -> list[dict[str, Any]]:
        terms = re.findall(r"\w{3,}", query.casefold())[:12]
        if not terms:
            return []
        clauses = " OR ".join("lower(prompt || ' ' || response) LIKE ? ESCAPE '\\'" for _ in terms)
        args = ["%" + t.replace("_", "\\_") + "%" for t in terms]
        with connect(self.database_path) as conn:
            rows = conn.execute(f"SELECT * FROM learning_experiences WHERE ({clauses}) "
                                + ("AND verified=1 " if verified_only else "")
                                + "ORDER BY created_at DESC LIMIT ?", (*args, max(1, min(limit, 100)))).fetchall()
        return [dict(row) for row in rows]

    def training_examples(self) -> list[dict[str, Any]]:
        with connect(self.database_path) as conn:
            rows = conn.execute("SELECT * FROM learning_experiences WHERE verified=1 AND training_allowed=1 "
                                "ORDER BY id").fetchall()
        return [dict(row) for row in rows]

    def export(self, path: Path, *, training_only: bool = True) -> int:
        if training_only:
            rows = self.training_examples()
        else:
            with connect(self.database_path) as conn:
                rows = [dict(r) for r in conn.execute("SELECT * FROM learning_experiences ORDER BY id")]
        for row in rows:
            validator = validate_training_text if training_only else validate_text
            validator(row["prompt"], row["response"], row["evidence"] or "unverified")
        with path.open("x", encoding="utf-8") as handle:
            for row in rows:
                handle.write(json.dumps(row, ensure_ascii=False) + "\n")
        return len(rows)
