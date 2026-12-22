"""Migraciones de esquema versionadas.

Antes de esto, `init_db()` era un `CREATE TABLE IF NOT EXISTS` suelto: servía
mientras el esquema no cambiara nunca, pero el Second Brain agrega tablas y
una base creada por una versión vieja de JARVIS quedaría a mitad de camino
sin que nadie se entere.

El contrato es el mínimo que resuelve el problema de verdad:

- Cada migración tiene un `version` entero consecutivo y es **idempotente**.
- `schema_version` guarda hasta dónde se aplicó, con marca de tiempo.
- Aplicar migraciones sobre una base ya al día es un no-op.
- Las migraciones **solo agregan**. Nada de `DROP` ni de `DELETE`: una
  migración que puede perder datos del usuario no se ejecuta sola.

La migración 1 reproduce el esquema original tal cual (`IF NOT EXISTS`), así
que una base existente creada antes de este módulo se adopta sin tocar una
sola fila.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone

from app.core.logging_setup import get_logger

log = get_logger("migrations")


@dataclass(frozen=True)
class Migration:
    version: int
    name: str
    sql: str


_SCHEMA_VERSION_TABLE = """
CREATE TABLE IF NOT EXISTS schema_version (
    version INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    applied_at TEXT NOT NULL
);
"""

_M1_BASELINE = """
CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT NOT NULL,
    action TEXT NOT NULL,
    tool_name TEXT,
    risk_level INTEGER NOT NULL,
    parameters TEXT,
    result TEXT,
    authorized INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS conversations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT NOT NULL,
    role TEXT NOT NULL,
    content TEXT NOT NULL
);
"""

_M2_KNOWLEDGE_GRAPH = """
CREATE TABLE IF NOT EXISTS knowledge_nodes (
    node_id TEXT PRIMARY KEY,
    node_key TEXT NOT NULL,
    name TEXT NOT NULL,
    entity_type TEXT NOT NULL,
    kind TEXT NOT NULL,
    layer TEXT NOT NULL,
    content TEXT NOT NULL DEFAULT '',
    confidence REAL NOT NULL,
    importance REAL NOT NULL,
    provenance TEXT NOT NULL,
    metadata TEXT NOT NULL DEFAULT '{}',
    embedding TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    last_verified TEXT
);

CREATE INDEX IF NOT EXISTS idx_knowledge_nodes_key ON knowledge_nodes (node_key);
CREATE INDEX IF NOT EXISTS idx_knowledge_nodes_type ON knowledge_nodes (entity_type);
CREATE INDEX IF NOT EXISTS idx_knowledge_nodes_layer ON knowledge_nodes (layer);

CREATE TABLE IF NOT EXISTS knowledge_relations (
    relation_id TEXT PRIMARY KEY,
    source_id TEXT NOT NULL,
    target_id TEXT NOT NULL,
    type TEXT NOT NULL,
    confidence REAL NOT NULL,
    provenance TEXT NOT NULL,
    metadata TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    UNIQUE (source_id, target_id, type)
);

CREATE INDEX IF NOT EXISTS idx_knowledge_relations_source ON knowledge_relations (source_id);
CREATE INDEX IF NOT EXISTS idx_knowledge_relations_target ON knowledge_relations (target_id);
"""


_M3_DOCUMENTS_AND_CHUNKS = """
CREATE TABLE IF NOT EXISTS knowledge_documents (
    document_id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    media_type TEXT NOT NULL,
    locator TEXT NOT NULL,
    fingerprint TEXT NOT NULL,
    provenance TEXT NOT NULL,
    metadata TEXT NOT NULL DEFAULT '{}',
    chunk_count INTEGER NOT NULL DEFAULT 0,
    ingested_at TEXT NOT NULL,
    UNIQUE (locator)
);

CREATE INDEX IF NOT EXISTS idx_knowledge_documents_fp ON knowledge_documents (fingerprint);

CREATE TABLE IF NOT EXISTS knowledge_chunks (
    chunk_id TEXT PRIMARY KEY,
    document_id TEXT NOT NULL,
    chunk_index INTEGER NOT NULL,
    text TEXT NOT NULL,
    section TEXT NOT NULL DEFAULT '',
    start_offset INTEGER NOT NULL DEFAULT 0,
    end_offset INTEGER NOT NULL DEFAULT 0,
    fingerprint TEXT NOT NULL,
    provenance TEXT NOT NULL,
    metadata TEXT NOT NULL DEFAULT '{}',
    embedding BLOB,
    embedding_model TEXT,
    embedding_dim INTEGER,
    UNIQUE (document_id, chunk_index)
);

CREATE INDEX IF NOT EXISTS idx_knowledge_chunks_document ON knowledge_chunks (document_id);
CREATE INDEX IF NOT EXISTS idx_knowledge_chunks_embedded ON knowledge_chunks (embedding_model);
"""

# Historial de ejecuciones de workflows (`app/workflows/`). `steps` es JSON
# con el resultado de cada paso; también de acá sale el `last_run` que usa
# el scheduler (ejecuciones con trigger 'programado').
_M4_WORKFLOW_RUNS = """
CREATE TABLE IF NOT EXISTS workflow_runs (
    run_id TEXT PRIMARY KEY,
    workflow TEXT NOT NULL,
    trigger TEXT NOT NULL,
    status TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    inputs TEXT NOT NULL DEFAULT '{}',
    steps TEXT NOT NULL DEFAULT '[]',
    error TEXT
);

CREATE INDEX IF NOT EXISTS idx_workflow_runs_workflow ON workflow_runs (workflow, started_at);
"""

# Definiciones de workflows. Viven acá y no como notas del vault a
# propósito: el vault lo pueden escribir otras tools (guardar_nota,
# escribir_archivo) y un workflow programado corre solo — tiene que haber
# pasado por `crear_workflow` (validación + confirmación), no aparecer
# porque alguien dejó un bloque YAML en una nota. `name_key` = nombre en
# minúsculas: dos workflows no pueden llamarse igual cambiando mayúsculas.
_M5_WORKFLOW_DEFINITIONS = """
CREATE TABLE IF NOT EXISTS workflow_definitions (
    name_key TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    source TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
"""

# Núcleo del Autonomous Income Engine. Las oportunidades guardan evidencia
# separada de las estimaciones: una hipótesis comercial nunca puede presentarse
# como demanda verificada solo porque alguien asignó una puntuación alta.
_M6_BUSINESS_OPPORTUNITIES = """
CREATE TABLE IF NOT EXISTS business_opportunities (
    opportunity_id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    problem TEXT NOT NULL,
    target_customer TEXT NOT NULL,
    evidence TEXT NOT NULL DEFAULT '[]',
    estimates TEXT NOT NULL DEFAULT '{}',
    score REAL,
    confidence REAL NOT NULL DEFAULT 0,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_business_opportunities_status
    ON business_opportunities (status, score DESC);
"""

_M7_BUSINESS_RESEARCH_REPORTS = """
CREATE TABLE IF NOT EXISTS business_research_reports (
    report_id TEXT PRIMARY KEY,
    query TEXT NOT NULL,
    summary TEXT NOT NULL,
    sources TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_business_research_reports_created
    ON business_research_reports (created_at DESC);
"""

# Planes derivados de oportunidades ya validadas. El contenido completo se
# conserva como JSON para que las tareas, dependencias y gates formen una
# instantánea auditable aun cuando el planificador evolucione.
_M8_BUSINESS_PLANS = """
CREATE TABLE IF NOT EXISTS business_plans (
    plan_id TEXT PRIMARY KEY,
    opportunity_id TEXT NOT NULL,
    title TEXT NOT NULL,
    status TEXT NOT NULL,
    plan_data TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_business_plans_opportunity
    ON business_plans (opportunity_id, updated_at DESC);
"""

# CRM local del Sales Engine. Almacena solo datos que el usuario registra y
# estados del embudo; no es una cola de envíos ni automatiza contacto alguno.
_M9_BUSINESS_CRM = """
CREATE TABLE IF NOT EXISTS business_leads (
    lead_id TEXT PRIMARY KEY,
    organization TEXT NOT NULL,
    contact_name TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT '',
    opportunity_id TEXT,
    stage TEXT NOT NULL,
    estimated_value REAL,
    next_action TEXT NOT NULL DEFAULT '',
    next_action_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_business_leads_stage
    ON business_leads (stage, updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_business_leads_opportunity
    ON business_leads (opportunity_id, updated_at DESC);

CREATE TABLE IF NOT EXISTS business_lead_notes (
    note_id TEXT PRIMARY KEY,
    lead_id TEXT NOT NULL,
    content TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_business_lead_notes_lead
    ON business_lead_notes (lead_id, created_at ASC);
"""

# Libro financiero deliberadamente manual. No representa el estado de una
# cuenta bancaria ni una pasarela de pagos: cada fila conserva su procedencia
# para que los cálculos posteriores no inventen ingresos o gastos.
_M10_BUSINESS_FINANCE = """
CREATE TABLE IF NOT EXISTS business_finance_entries (
    entry_id TEXT PRIMARY KEY,
    entry_type TEXT NOT NULL,
    amount REAL NOT NULL,
    currency TEXT NOT NULL,
    category TEXT NOT NULL,
    description TEXT NOT NULL,
    opportunity_id TEXT,
    occurred_at TEXT NOT NULL,
    provenance TEXT NOT NULL DEFAULT 'manual',
    recorded_at TEXT NOT NULL,
    CHECK (entry_type IN ('income', 'expense')),
    CHECK (amount > 0),
    CHECK (provenance = 'manual')
);

CREATE INDEX IF NOT EXISTS idx_business_finance_entries_scope
    ON business_finance_entries (currency, opportunity_id, occurred_at DESC);
"""

_M11_BUSINESS_EXPERIMENTS = """
CREATE TABLE IF NOT EXISTS business_experiments (
    experiment_id TEXT PRIMARY KEY,
    opportunity_id TEXT,
    status TEXT NOT NULL,
    currency TEXT NOT NULL,
    experiment_data TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_business_experiments_status
    ON business_experiments (status, updated_at DESC);
"""

#: Orden de aplicación. Agregar siempre al final, nunca renumerar.
MIGRATIONS: tuple[Migration, ...] = (
    Migration(1, "baseline_audit_and_conversations", _M1_BASELINE),
    Migration(2, "knowledge_graph", _M2_KNOWLEDGE_GRAPH),
    Migration(3, "documents_and_chunks", _M3_DOCUMENTS_AND_CHUNKS),
    Migration(4, "workflow_runs", _M4_WORKFLOW_RUNS),
    Migration(5, "workflow_definitions", _M5_WORKFLOW_DEFINITIONS),
    Migration(6, "business_opportunities", _M6_BUSINESS_OPPORTUNITIES),
    Migration(7, "business_research_reports", _M7_BUSINESS_RESEARCH_REPORTS),
    Migration(8, "business_plans", _M8_BUSINESS_PLANS),
    Migration(9, "business_crm", _M9_BUSINESS_CRM),
    Migration(10, "business_finance", _M10_BUSINESS_FINANCE),
    Migration(11, "business_experiments", _M11_BUSINESS_EXPERIMENTS),
    Migration(12, "verified_learning_experiences", """
CREATE TABLE IF NOT EXISTS learning_experiences (
    id TEXT PRIMARY KEY, created_at TEXT NOT NULL,
    prompt TEXT NOT NULL, response TEXT NOT NULL, model TEXT NOT NULL,
    category TEXT NOT NULL, fingerprint TEXT NOT NULL UNIQUE,
    verified INTEGER NOT NULL DEFAULT 0 CHECK(verified IN (0,1)),
    training_allowed INTEGER NOT NULL DEFAULT 0 CHECK(training_allowed IN (0,1)),
    evidence TEXT NOT NULL DEFAULT '', verifier TEXT NOT NULL DEFAULT '',
    verified_at TEXT,
    CHECK(training_allowed=0 OR verified=1)
);
CREATE INDEX IF NOT EXISTS idx_learning_verified ON learning_experiences(verified, created_at);
"""),
)

LATEST_VERSION = MIGRATIONS[-1].version


def current_version(conn: sqlite3.Connection) -> int:
    """Versión aplicada. `0` si la base nunca vio una migración."""
    conn.executescript(_SCHEMA_VERSION_TABLE)
    row = conn.execute("SELECT MAX(version) AS v FROM schema_version").fetchone()
    return int(row["v"]) if row is not None and row["v"] is not None else 0


def apply_migrations(conn: sqlite3.Connection) -> list[Migration]:
    """Aplica las migraciones pendientes en orden. Devuelve las aplicadas
    (lista vacía si ya estaba al día). Cada migración se registra en
    `schema_version` en la misma transacción que la ejecuta: si falla a
    mitad, no queda anotada como aplicada."""
    desde = current_version(conn)
    aplicadas: list[Migration] = []

    for migration in MIGRATIONS:
        if migration.version <= desde:
            continue
        log.info("Aplicando migración %d (%s)", migration.version, migration.name)
        conn.executescript(migration.sql)
        conn.execute(
            "INSERT INTO schema_version (version, name, applied_at) VALUES (?, ?, ?)",
            (migration.version, migration.name, datetime.now(timezone.utc).isoformat()),
        )
        conn.commit()
        aplicadas.append(migration)

    if aplicadas:
        log.info("Esquema actualizado a la versión %d", LATEST_VERSION)
    return aplicadas
