"""Dynamic Evolution Target Registry schema (additive migration v11)."""

EVOLUTION_TARGET_SCHEMA_SQL = r"""
CREATE TABLE IF NOT EXISTS evolution_targets (
    target_id TEXT PRIMARY KEY,
    target_type TEXT NOT NULL,
    display_name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    owner_module TEXT NOT NULL DEFAULT '',
    lifecycle_status TEXT NOT NULL DEFAULT 'ACTIVE'
        CHECK(lifecycle_status IN ('ACTIVE','PAUSED','RETIRED')),
    integration_status TEXT NOT NULL DEFAULT 'DECLARED'
        CHECK(integration_status IN ('DECLARED','ADAPTER_READY','CONNECTED','OPERATIONAL','BLOCKED')),
    workspace_key TEXT NOT NULL DEFAULT '',
    benchmark_key TEXT NOT NULL DEFAULT '',
    evaluator_key TEXT NOT NULL DEFAULT '',
    allowed_strategies_json TEXT NOT NULL DEFAULT '[]',
    release_policy_json TEXT NOT NULL DEFAULT '{}',
    metadata_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    retired_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_evolution_targets_status
ON evolution_targets(lifecycle_status, integration_status, updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_evolution_targets_type
ON evolution_targets(target_type, lifecycle_status, display_name);

CREATE TABLE IF NOT EXISTS evolution_target_tracks (
    target_id TEXT NOT NULL REFERENCES evolution_targets(target_id) ON DELETE CASCADE,
    track_id TEXT NOT NULL,
    track_type TEXT NOT NULL,
    display_name TEXT NOT NULL,
    integration_status TEXT NOT NULL DEFAULT 'DECLARED'
        CHECK(integration_status IN ('DECLARED','ADAPTER_READY','CONNECTED','OPERATIONAL','BLOCKED','PLANNED')),
    benchmark_key TEXT NOT NULL DEFAULT '',
    evaluator_key TEXT NOT NULL DEFAULT '',
    allowed_strategies_json TEXT NOT NULL DEFAULT '[]',
    metadata_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY(target_id, track_id)
);
CREATE INDEX IF NOT EXISTS idx_evolution_target_tracks_type
ON evolution_target_tracks(target_id, track_type, integration_status);

CREATE TABLE IF NOT EXISTS evolution_target_dependencies (
    target_id TEXT NOT NULL REFERENCES evolution_targets(target_id) ON DELETE CASCADE,
    depends_on_target_id TEXT NOT NULL REFERENCES evolution_targets(target_id) ON DELETE RESTRICT,
    dependency_type TEXT NOT NULL DEFAULT 'REQUIRES',
    impact_policy_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    PRIMARY KEY(target_id, depends_on_target_id, dependency_type),
    CHECK(target_id <> depends_on_target_id)
);
CREATE INDEX IF NOT EXISTS idx_evolution_target_dependencies_reverse
ON evolution_target_dependencies(depends_on_target_id, target_id);

CREATE TABLE IF NOT EXISTS evolution_target_bindings (
    target_id TEXT NOT NULL REFERENCES evolution_targets(target_id) ON DELETE CASCADE,
    binding_type TEXT NOT NULL,
    binding_key TEXT NOT NULL,
    binding_status TEXT NOT NULL DEFAULT 'ACTIVE'
        CHECK(binding_status IN ('ACTIVE','DISABLED')),
    config_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY(target_id, binding_type, binding_key)
);
CREATE INDEX IF NOT EXISTS idx_evolution_target_bindings_lookup
ON evolution_target_bindings(binding_type, binding_key, binding_status);
CREATE UNIQUE INDEX IF NOT EXISTS idx_evolution_target_bindings_unique_active
ON evolution_target_bindings(binding_type, binding_key)
WHERE binding_status='ACTIVE';

CREATE TRIGGER IF NOT EXISTS trg_evolution_target_dependency_no_update
BEFORE UPDATE ON evolution_target_dependencies
BEGIN
    SELECT RAISE(ABORT, 'evolution target dependency rows are replaced, not updated');
END;
"""
