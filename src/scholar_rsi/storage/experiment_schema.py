"""Additive SQLite schema for P6 research experiment execution."""

P6_SCHEMA_SQL = r"""
CREATE TABLE IF NOT EXISTS experiment_protocols (
    id TEXT PRIMARY KEY,
    project_id TEXT REFERENCES projects(id) ON DELETE SET NULL,
    artifact_id TEXT UNIQUE REFERENCES artifacts(id) ON DELETE SET NULL,
    title TEXT NOT NULL,
    hypothesis TEXT NOT NULL,
    protocol_json TEXT NOT NULL DEFAULT '{}',
    protocol_hash TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'ACTIVE',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_experiment_protocols_project
    ON experiment_protocols(project_id, created_at DESC);

CREATE TABLE IF NOT EXISTS experiment_runs (
    id TEXT PRIMARY KEY,
    protocol_id TEXT NOT NULL REFERENCES experiment_protocols(id) ON DELETE RESTRICT,
    project_id TEXT REFERENCES projects(id) ON DELETE SET NULL,
    parent_run_id TEXT REFERENCES experiment_runs(id) ON DELETE SET NULL,
    backend TEXT NOT NULL,
    status TEXT NOT NULL,
    run_dir TEXT NOT NULL,
    working_dir TEXT NOT NULL DEFAULT '',
    command_json TEXT NOT NULL DEFAULT '[]',
    manifest_json TEXT NOT NULL DEFAULT '{}',
    manifest_hash TEXT NOT NULL DEFAULT '',
    config_hash TEXT NOT NULL DEFAULT '',
    pid INTEGER,
    remote_job_id TEXT NOT NULL DEFAULT '',
    remote_profile_json TEXT NOT NULL DEFAULT '{}',
    log_path TEXT NOT NULL DEFAULT '',
    result_summary_json TEXT NOT NULL DEFAULT '{}',
    exit_code INTEGER,
    error_text TEXT NOT NULL DEFAULT '',
    started_at TEXT,
    updated_at TEXT NOT NULL,
    finished_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_experiment_runs_project
    ON experiment_runs(project_id, updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_experiment_runs_protocol
    ON experiment_runs(protocol_id, updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_experiment_runs_status
    ON experiment_runs(status, updated_at DESC);

CREATE TABLE IF NOT EXISTS experiment_run_events (
    id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES experiment_runs(id) ON DELETE CASCADE,
    event_type TEXT NOT NULL,
    payload_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_experiment_run_events_run
    ON experiment_run_events(run_id, created_at DESC);

CREATE TABLE IF NOT EXISTS experiment_results (
    id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES experiment_runs(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    metric TEXT NOT NULL,
    value_text TEXT NOT NULL,
    unit TEXT NOT NULL DEFAULT '',
    source_path TEXT NOT NULL DEFAULT '',
    sha256 TEXT NOT NULL DEFAULT '',
    metadata_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    UNIQUE(run_id, sha256, metric)
);
CREATE INDEX IF NOT EXISTS idx_experiment_results_run
    ON experiment_results(run_id, metric);

CREATE TABLE IF NOT EXISTS experiment_failures (
    id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES experiment_runs(id) ON DELETE CASCADE,
    memory_id TEXT REFERENCES memory_items(id) ON DELETE SET NULL,
    category TEXT NOT NULL,
    summary TEXT NOT NULL,
    detail TEXT NOT NULL DEFAULT '',
    resolution TEXT NOT NULL DEFAULT '',
    metadata_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    UNIQUE(run_id, category)
);
CREATE INDEX IF NOT EXISTS idx_experiment_failures_run
    ON experiment_failures(run_id, created_at DESC);
"""
