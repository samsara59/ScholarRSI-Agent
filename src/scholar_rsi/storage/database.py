"""SQLite database infrastructure for ScholarRSI P2.

Connections are short-lived and created per operation. WAL, foreign keys and
busy timeout are enabled consistently. Schema upgrades are versioned and
idempotent.
"""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

SCHEMA_VERSION = 12

SCHEMA_SQL = r"""
CREATE TABLE IF NOT EXISTS projects (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    slug TEXT NOT NULL UNIQUE,
    description TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'ACTIVE',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    archived_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_projects_status ON projects(status, updated_at DESC);

CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    project_id TEXT REFERENCES projects(id) ON DELETE SET NULL,
    title TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'ACTIVE',
    started_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    ended_at TEXT,
    recovery_snapshot_id TEXT
);
CREATE INDEX IF NOT EXISTS idx_sessions_project ON sessions(project_id, started_at DESC);
CREATE INDEX IF NOT EXISTS idx_sessions_status ON sessions(status, last_seen_at DESC);

CREATE TABLE IF NOT EXISTS memory_items (
    id TEXT PRIMARY KEY,
    scope TEXT NOT NULL CHECK(scope IN ('SESSION','PROJECT','GLOBAL')),
    project_id TEXT REFERENCES projects(id) ON DELETE SET NULL,
    session_id TEXT REFERENCES sessions(id) ON DELETE SET NULL,
    category TEXT NOT NULL DEFAULT 'NOTE',
    title TEXT NOT NULL,
    content TEXT NOT NULL,
    source_type TEXT NOT NULL DEFAULT 'USER',
    source_ref TEXT NOT NULL DEFAULT '',
    importance INTEGER NOT NULL DEFAULT 3 CHECK(importance BETWEEN 1 AND 5),
    confidence REAL NOT NULL DEFAULT 1.0 CHECK(confidence >= 0.0 AND confidence <= 1.0),
    tags_json TEXT NOT NULL DEFAULT '[]',
    metadata_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    archived_at TEXT,
    CHECK(scope != 'SESSION' OR session_id IS NOT NULL),
    CHECK(scope != 'PROJECT' OR project_id IS NOT NULL)
);
CREATE INDEX IF NOT EXISTS idx_memory_scope_project ON memory_items(scope, project_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_memory_session ON memory_items(session_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_memory_category ON memory_items(category, created_at DESC);

CREATE TABLE IF NOT EXISTS artifacts (
    id TEXT PRIMARY KEY,
    project_id TEXT REFERENCES projects(id) ON DELETE SET NULL,
    artifact_type TEXT NOT NULL,
    title TEXT NOT NULL,
    payload_json TEXT NOT NULL DEFAULT '{}',
    file_path TEXT NOT NULL DEFAULT '',
    sha256 TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'ACTIVE',
    version_no INTEGER NOT NULL DEFAULT 1,
    supersedes_id TEXT REFERENCES artifacts(id) ON DELETE SET NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    archived_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_artifacts_project_type ON artifacts(project_id, artifact_type, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_artifacts_title_version ON artifacts(project_id, artifact_type, title, version_no DESC);

CREATE TABLE IF NOT EXISTS events (
    id TEXT PRIMARY KEY,
    project_id TEXT REFERENCES projects(id) ON DELETE SET NULL,
    session_id TEXT REFERENCES sessions(id) ON DELETE SET NULL,
    event_type TEXT NOT NULL,
    entity_type TEXT NOT NULL DEFAULT '',
    entity_id TEXT NOT NULL DEFAULT '',
    payload_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_events_project_time ON events(project_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_events_session_time ON events(session_id, created_at DESC);

CREATE TABLE IF NOT EXISTS snapshots (
    id TEXT PRIMARY KEY,
    project_id TEXT REFERENCES projects(id) ON DELETE SET NULL,
    session_id TEXT REFERENCES sessions(id) ON DELETE SET NULL,
    snapshot_type TEXT NOT NULL,
    content_json TEXT NOT NULL,
    checksum TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_snapshots_session ON snapshots(session_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_snapshots_project ON snapshots(project_id, created_at DESC);

CREATE TABLE IF NOT EXISTS app_settings (
    key TEXT PRIMARY KEY,
    value_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS task_runs (
    id TEXT PRIMARY KEY,
    project_id TEXT REFERENCES projects(id) ON DELETE SET NULL,
    session_id TEXT REFERENCES sessions(id) ON DELETE SET NULL,
    task_type TEXT NOT NULL,
    title TEXT NOT NULL,
    status TEXT NOT NULL,
    input_json TEXT NOT NULL DEFAULT '{}',
    output_json TEXT NOT NULL DEFAULT '{}',
    error_text TEXT NOT NULL DEFAULT '',
    started_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    finished_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_task_runs_project ON task_runs(project_id, updated_at DESC);

CREATE TABLE IF NOT EXISTS memory_conflicts (
    id TEXT PRIMARY KEY,
    memory_a_id TEXT NOT NULL REFERENCES memory_items(id) ON DELETE CASCADE,
    memory_b_id TEXT NOT NULL REFERENCES memory_items(id) ON DELETE CASCADE,
    reason TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'PENDING_REVIEW',
    resolution TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    reviewed_at TEXT,
    UNIQUE(memory_a_id, memory_b_id)
);
CREATE INDEX IF NOT EXISTS idx_memory_conflicts_status ON memory_conflicts(status, created_at DESC);

CREATE TABLE IF NOT EXISTS schema_migrations (
    version INTEGER PRIMARY KEY,
    applied_at TEXT NOT NULL
);
"""


class Database:
    """SQLite connection and schema lifecycle manager."""

    def __init__(self, path: str | Path, timeout_seconds: float = 15.0):
        self.path = Path(path).expanduser().resolve()
        self.timeout_seconds = float(timeout_seconds)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(
            str(self.path), timeout=self.timeout_seconds, isolation_level=None
        )
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute(f"PRAGMA busy_timeout = {int(self.timeout_seconds * 1000)}")
        return conn

    @contextmanager
    def read(self) -> Iterator[sqlite3.Connection]:
        """Yield a read connection and always close it."""
        conn = self.connect()
        try:
            yield conn
        finally:
            conn.close()

    @contextmanager
    def transaction(self, immediate: bool = True) -> Iterator[sqlite3.Connection]:
        conn = self.connect()
        try:
            conn.execute("BEGIN IMMEDIATE" if immediate else "BEGIN")
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _initialize(self) -> None:
        from .literature_schema import P3_SCHEMA_SQL
        from .rag_schema import P4_SCHEMA_SQL
        from .idea_schema import P5_SCHEMA_SQL
        from .experiment_schema import P6_SCHEMA_SQL
        from .manuscript_schema import P7_SCHEMA_SQL
        from .critic_schema import P8_SCHEMA_SQL
        from .annotation_intake_schema import ANNOTATION_INTAKE_SCHEMA_SQL
        from .evolution_target_schema import EVOLUTION_TARGET_SCHEMA_SQL
        from .evolution_runtime_schema import EVOLUTION_RUNTIME_SCHEMA_SQL

        # Historical model-only revisions 8 and 10 are intentionally left alone.
        # Existing model records are never dropped or read by the workbench.
        migrations = {
            1: SCHEMA_SQL, 2: P3_SCHEMA_SQL, 3: P4_SCHEMA_SQL, 4: P5_SCHEMA_SQL,
            5: P6_SCHEMA_SQL, 6: P7_SCHEMA_SQL, 7: P8_SCHEMA_SQL,
            9: ANNOTATION_INTAKE_SCHEMA_SQL, 11: EVOLUTION_TARGET_SCHEMA_SQL,
            12: EVOLUTION_RUNTIME_SCHEMA_SQL,
        }
        conn = self.connect()
        try:
            current = conn.execute("PRAGMA user_version").fetchone()[0]
            if current > SCHEMA_VERSION:
                raise RuntimeError(f"数据库版本 {current} 高于程序支持的 {SCHEMA_VERSION}")
            conn.execute("PRAGMA journal_mode = WAL")
            conn.execute("PRAGMA synchronous = NORMAL")
            for number, sql in migrations.items():
                if number > current:
                    conn.executescript(
                        "BEGIN IMMEDIATE;\n" + sql +
                        f"\nINSERT OR IGNORE INTO schema_migrations(version, applied_at) "
                        f"VALUES({number},datetime('now'));\nPRAGMA user_version={number};\nCOMMIT;"
                    )

            # P3/P4/P5/P6/P7 migrations are additive: they create new tables and indexes
            # without rewriting or deleting existing P1/P2/P3 records.
            try:
                conn.execute(
                    "CREATE VIRTUAL TABLE IF NOT EXISTS memory_fts USING fts5("
                    "memory_id UNINDEXED, title, content, category, tags)"
                )
                conn.executescript(
                    """
                    CREATE TRIGGER IF NOT EXISTS memory_fts_insert AFTER INSERT ON memory_items
                    WHEN NEW.archived_at IS NULL BEGIN
                        INSERT INTO memory_fts(memory_id,title,content,category,tags)
                        VALUES(NEW.id,NEW.title,NEW.content,NEW.category,NEW.tags_json);
                    END;
                    CREATE TRIGGER IF NOT EXISTS memory_fts_delete AFTER DELETE ON memory_items BEGIN
                        DELETE FROM memory_fts WHERE memory_id=OLD.id;
                    END;
                    CREATE TRIGGER IF NOT EXISTS memory_fts_update AFTER UPDATE ON memory_items BEGIN
                        DELETE FROM memory_fts WHERE memory_id=OLD.id;
                        INSERT INTO memory_fts(memory_id,title,content,category,tags)
                        SELECT NEW.id,NEW.title,NEW.content,NEW.category,NEW.tags_json
                        WHERE NEW.archived_at IS NULL;
                    END;
                    """
                )
                indexed = conn.execute("SELECT COUNT(*) FROM memory_fts").fetchone()[0]
                total = conn.execute(
                    "SELECT COUNT(*) FROM memory_items WHERE archived_at IS NULL"
                ).fetchone()[0]
                if indexed != total:
                    conn.execute("DELETE FROM memory_fts")
                    conn.execute(
                        "INSERT INTO memory_fts(memory_id,title,content,category,tags) "
                        "SELECT id,title,content,category,tags_json FROM memory_items "
                        "WHERE archived_at IS NULL"
                    )
            except sqlite3.OperationalError:
                # LIKE search remains available if the SQLite build lacks FTS5.
                pass
        finally:
            conn.close()

    def integrity_check(self) -> dict:
        conn = self.connect()
        try:
            integrity = [row[0] for row in conn.execute("PRAGMA integrity_check")]
            foreign_keys = [tuple(row) for row in conn.execute("PRAGMA foreign_key_check")]
            return {
                "integrity_check": integrity,
                "foreign_key_errors": foreign_keys,
                "ok": integrity == ["ok"] and not foreign_keys,
            }
        finally:
            conn.close()

    def checkpoint(self) -> None:
        conn = self.connect()
        try:
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        finally:
            conn.close()
