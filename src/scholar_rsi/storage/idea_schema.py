"""Additive SQLite schema for P5 research gaps, idea versions and BATTLE."""

P5_SCHEMA_SQL = r"""
CREATE TABLE IF NOT EXISTS research_gaps (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    query TEXT NOT NULL,
    retrieval_mode TEXT NOT NULL,
    llm_provider TEXT NOT NULL,
    llm_model TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'GAP_PENDING_HUMAN_REVIEW'
        CHECK(status IN ('GAP_PENDING_HUMAN_REVIEW','ACCEPTED','REJECTED','NEEDS_REVISION','ARCHIVED')),
    result_json TEXT NOT NULL,
    evidence_packet_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    archived_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_research_gaps_project
ON research_gaps(project_id,status,created_at DESC);

CREATE TABLE IF NOT EXISTS research_gap_evidence_links (
    id TEXT PRIMARY KEY,
    gap_id TEXT NOT NULL REFERENCES research_gaps(id) ON DELETE RESTRICT,
    evidence_id TEXT NOT NULL,
    source_id TEXT NOT NULL REFERENCES literature_sources(id) ON DELETE RESTRICT,
    chunk_id TEXT NOT NULL REFERENCES literature_chunks(id) ON DELETE RESTRICT,
    quote_sha256 TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    UNIQUE(gap_id,evidence_id)
);
CREATE INDEX IF NOT EXISTS idx_gap_evidence_source
ON research_gap_evidence_links(source_id,chunk_id);

CREATE TABLE IF NOT EXISTS research_ideas (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    origin_gap_id TEXT REFERENCES research_gaps(id) ON DELETE SET NULL,
    title TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'DRAFT'
        CHECK(status IN ('DRAFT','GENERATED_PENDING_HUMAN_REVIEW',
                         'BATTLE_COMPLETED_PENDING_HUMAN_REVIEW',
                         'HUMAN_APPROVED','NEEDS_REVISION','REJECTED','ARCHIVED')),
    current_version_no INTEGER NOT NULL DEFAULT 1 CHECK(current_version_no >= 1),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    archived_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_research_ideas_project
ON research_ideas(project_id,status,updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_research_ideas_gap
ON research_ideas(origin_gap_id,created_at DESC);

CREATE TABLE IF NOT EXISTS idea_versions (
    id TEXT PRIMARY KEY,
    idea_id TEXT NOT NULL REFERENCES research_ideas(id) ON DELETE RESTRICT,
    version_no INTEGER NOT NULL CHECK(version_no >= 1),
    title TEXT NOT NULL,
    content_json TEXT NOT NULL,
    evidence_packet_json TEXT NOT NULL DEFAULT '{"evidence":[]}',
    generation_meta_json TEXT NOT NULL DEFAULT '{}',
    change_reason TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    UNIQUE(idea_id,version_no)
);
CREATE INDEX IF NOT EXISTS idx_idea_versions_history
ON idea_versions(idea_id,version_no DESC);

CREATE TABLE IF NOT EXISTS idea_evidence_links (
    id TEXT PRIMARY KEY,
    idea_version_id TEXT NOT NULL REFERENCES idea_versions(id) ON DELETE RESTRICT,
    evidence_id TEXT NOT NULL,
    source_id TEXT NOT NULL REFERENCES literature_sources(id) ON DELETE RESTRICT,
    chunk_id TEXT NOT NULL REFERENCES literature_chunks(id) ON DELETE RESTRICT,
    evidence_role TEXT NOT NULL DEFAULT 'BACKGROUND',
    quote_sha256 TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    UNIQUE(idea_version_id,evidence_id)
);
CREATE INDEX IF NOT EXISTS idx_idea_evidence_source
ON idea_evidence_links(source_id,chunk_id);

CREATE TABLE IF NOT EXISTS idea_battle_runs (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    idea_id TEXT NOT NULL REFERENCES research_ideas(id) ON DELETE RESTRICT,
    idea_version_id TEXT NOT NULL REFERENCES idea_versions(id) ON DELETE RESTRICT,
    status TEXT NOT NULL CHECK(status IN ('RUNNING','COMPLETED','FAILED')),
    retrieval_mode TEXT NOT NULL,
    llm_provider TEXT NOT NULL,
    support_model TEXT NOT NULL,
    opposition_model TEXT NOT NULL,
    judge_model TEXT NOT NULL,
    prompt_version TEXT NOT NULL,
    support_json TEXT NOT NULL DEFAULT '{}',
    opposition_json TEXT NOT NULL DEFAULT '{}',
    judge_json TEXT NOT NULL DEFAULT '{}',
    evidence_packet_json TEXT NOT NULL DEFAULT '{"evidence":[]}',
    retrieval_metadata_json TEXT NOT NULL DEFAULT '{}',
    error_text TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    completed_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_idea_battle_history
ON idea_battle_runs(idea_id,created_at DESC);
CREATE INDEX IF NOT EXISTS idx_idea_battle_project
ON idea_battle_runs(project_id,status,created_at DESC);

CREATE TABLE IF NOT EXISTS idea_human_decisions (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    idea_id TEXT NOT NULL REFERENCES research_ideas(id) ON DELETE RESTRICT,
    idea_version_id TEXT NOT NULL REFERENCES idea_versions(id) ON DELETE RESTRICT,
    battle_run_id TEXT REFERENCES idea_battle_runs(id) ON DELETE RESTRICT,
    decision TEXT NOT NULL CHECK(decision IN ('APPROVE','REVISE','REJECT')),
    reviewer TEXT NOT NULL,
    reason TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_idea_decisions_history
ON idea_human_decisions(idea_id,created_at DESC);

CREATE TABLE IF NOT EXISTS research_gap_decisions (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    gap_id TEXT NOT NULL REFERENCES research_gaps(id) ON DELETE RESTRICT,
    decision TEXT NOT NULL CHECK(decision IN ('ACCEPT','REVISE','REJECT')),
    reviewer TEXT NOT NULL,
    reason TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_gap_decisions_history
ON research_gap_decisions(gap_id,created_at DESC);
"""
