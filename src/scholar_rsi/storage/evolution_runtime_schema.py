"""Additive Evolution Runtime persistence schema (SQLite migration v12)."""

EVOLUTION_RUNTIME_SCHEMA_SQL = r"""
CREATE TABLE IF NOT EXISTS evolution_runs (
    run_id TEXT PRIMARY KEY,
    target_id TEXT NOT NULL REFERENCES evolution_targets(target_id) ON DELETE RESTRICT,
    track_id TEXT,
    project_id TEXT REFERENCES projects(id) ON DELETE SET NULL,
    session_id TEXT REFERENCES sessions(id) ON DELETE SET NULL,
    adapter_id TEXT NOT NULL,
    adapter_version TEXT NOT NULL,
    contract_version TEXT NOT NULL DEFAULT 'evolution-runtime/1.0',
    execution_mode TEXT NOT NULL CHECK(execution_mode IN ('COMPOSITE','GRANULAR')),
    status TEXT NOT NULL CHECK(status IN (
        'CREATED','QUEUED','RUNNING','WAITING_DEPENDENCY','BLOCKED',
        'FAILED','RECOVERY_REQUIRED','COMPLETED','CANCELLED'
    )),
    current_stage TEXT NOT NULL DEFAULT '',
    idempotency_key TEXT NOT NULL DEFAULT '',
    request_fingerprint TEXT NOT NULL,
    input_json TEXT NOT NULL DEFAULT '{}',
    result_json TEXT NOT NULL DEFAULT '{}',
    error_text TEXT NOT NULL DEFAULT '',
    baseline_version TEXT NOT NULL DEFAULT '',
    candidate_version TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    started_at TEXT,
    updated_at TEXT NOT NULL,
    finished_at TEXT,
    FOREIGN KEY(target_id, track_id)
        REFERENCES evolution_target_tracks(target_id, track_id) ON DELETE RESTRICT
);
CREATE INDEX IF NOT EXISTS idx_evolution_runs_target_time
ON evolution_runs(target_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_evolution_runs_track_time
ON evolution_runs(target_id, track_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_evolution_runs_status_time
ON evolution_runs(status, updated_at DESC);
CREATE UNIQUE INDEX IF NOT EXISTS idx_evolution_runs_idempotency
ON evolution_runs(target_id, ifnull(track_id,''), idempotency_key)
WHERE idempotency_key <> '';

CREATE TABLE IF NOT EXISTS evolution_run_steps (
    step_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES evolution_runs(run_id) ON DELETE CASCADE,
    stage_key TEXT NOT NULL,
    attempt INTEGER NOT NULL CHECK(attempt > 0),
    status TEXT NOT NULL CHECK(status IN (
        'PENDING','RUNNING','SUCCEEDED','FAILED','SKIPPED','BLOCKED','NOT_EMITTED'
    )),
    input_json TEXT NOT NULL DEFAULT '{}',
    output_json TEXT NOT NULL DEFAULT '{}',
    error_text TEXT NOT NULL DEFAULT '',
    idempotent INTEGER NOT NULL DEFAULT 0 CHECK(idempotent IN (0,1)),
    compensation_key TEXT NOT NULL DEFAULT '',
    started_at TEXT,
    finished_at TEXT,
    created_at TEXT NOT NULL,
    UNIQUE(run_id, stage_key, attempt)
);
CREATE INDEX IF NOT EXISTS idx_evolution_run_steps_order
ON evolution_run_steps(run_id, created_at, stage_key, attempt);

CREATE TABLE IF NOT EXISTS evolution_run_checkpoints (
    checkpoint_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES evolution_runs(run_id) ON DELETE CASCADE,
    step_id TEXT REFERENCES evolution_run_steps(step_id) ON DELETE SET NULL,
    stage_key TEXT NOT NULL,
    checkpoint_key TEXT NOT NULL,
    payload_json TEXT NOT NULL DEFAULT '{}',
    payload_sha256 TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(run_id, checkpoint_key)
);
CREATE INDEX IF NOT EXISTS idx_evolution_run_checkpoints_latest
ON evolution_run_checkpoints(run_id, created_at DESC);

CREATE TABLE IF NOT EXISTS evolution_run_metrics (
    metric_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES evolution_runs(run_id) ON DELETE CASCADE,
    target_id TEXT NOT NULL REFERENCES evolution_targets(target_id) ON DELETE RESTRICT,
    track_id TEXT,
    metric_key TEXT NOT NULL,
    metric_value REAL NOT NULL,
    metric_direction TEXT NOT NULL DEFAULT 'UNKNOWN'
        CHECK(metric_direction IN ('HIGHER_BETTER','LOWER_BETTER','TARGET_RANGE','UNKNOWN')),
    benchmark_id TEXT NOT NULL DEFAULT '',
    benchmark_version TEXT NOT NULL DEFAULT '',
    evaluator_id TEXT NOT NULL DEFAULT '',
    evaluator_version TEXT NOT NULL DEFAULT '',
    dataset_id TEXT NOT NULL DEFAULT '',
    dataset_version TEXT NOT NULL DEFAULT '',
    sample_scope TEXT NOT NULL DEFAULT '',
    role TEXT NOT NULL CHECK(role IN ('BASELINE','CANDIDATE','DELTA','AUXILIARY')),
    recorded_at TEXT NOT NULL,
    FOREIGN KEY(target_id, track_id)
        REFERENCES evolution_target_tracks(target_id, track_id) ON DELETE RESTRICT
);
CREATE INDEX IF NOT EXISTS idx_evolution_run_metrics_series
ON evolution_run_metrics(target_id, track_id, metric_key, benchmark_id,
                         benchmark_version, evaluator_id, evaluator_version,
                         dataset_id, dataset_version, recorded_at);
CREATE INDEX IF NOT EXISTS idx_evolution_run_metrics_run
ON evolution_run_metrics(run_id, role, metric_key);

CREATE TABLE IF NOT EXISTS evolution_run_artifacts (
    artifact_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL REFERENCES evolution_runs(run_id) ON DELETE CASCADE,
    target_id TEXT NOT NULL REFERENCES evolution_targets(target_id) ON DELETE RESTRICT,
    track_id TEXT,
    artifact_type TEXT NOT NULL,
    artifact_ref TEXT NOT NULL,
    artifact_version TEXT NOT NULL DEFAULT '',
    sha256 TEXT NOT NULL DEFAULT '',
    metadata_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    FOREIGN KEY(target_id, track_id)
        REFERENCES evolution_target_tracks(target_id, track_id) ON DELETE RESTRICT,
    UNIQUE(run_id, artifact_type, artifact_ref, artifact_version)
);
CREATE INDEX IF NOT EXISTS idx_evolution_run_artifacts_target
ON evolution_run_artifacts(target_id, track_id, artifact_type, created_at DESC);
"""
