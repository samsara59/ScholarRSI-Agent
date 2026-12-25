"""P8 Mentor Critic and shared evolutionary-data schema.

All records live in the existing ScholarRSI core SQLite database. This schema
is additive: it does not rewrite P1-P7 tables or create a second database.
"""

P8_SCHEMA_SQL = r"""
CREATE TABLE IF NOT EXISTS mentor_annotations (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    manuscript_id TEXT NOT NULL REFERENCES manuscripts(id) ON DELETE CASCADE,
    section_id TEXT REFERENCES manuscript_sections(id) ON DELETE SET NULL,
    section_key TEXT NOT NULL DEFAULT '',
    paragraph_index INTEGER,
    paragraph_locator TEXT NOT NULL DEFAULT '',
    manuscript_version_no INTEGER NOT NULL DEFAULT 0 CHECK(manuscript_version_no >= 0),
    source_type TEXT NOT NULL DEFAULT 'HUMAN',
    source_name TEXT NOT NULL DEFAULT '',
    source_sha256 TEXT NOT NULL DEFAULT '',
    source_locator TEXT NOT NULL DEFAULT '',
    quote TEXT NOT NULL DEFAULT '',
    comment TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT 'OTHER',
    rationale TEXT NOT NULL DEFAULT '',
    requested_action TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'PENDING'
        CHECK(status IN ('PENDING','CONFIRMED','REJECTED','RESOLVED','REOPENED')),
    legacy_artifact_id TEXT UNIQUE,
    provenance_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_mentor_annotations_project
ON mentor_annotations(project_id, manuscript_id, status, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_mentor_annotations_section
ON mentor_annotations(manuscript_id, section_key, paragraph_index);

CREATE TABLE IF NOT EXISTS critic_reviews (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    manuscript_id TEXT NOT NULL REFERENCES manuscripts(id) ON DELETE CASCADE,
    section_id TEXT REFERENCES manuscript_sections(id) ON DELETE SET NULL,
    section_key TEXT NOT NULL DEFAULT '',
    version_no INTEGER NOT NULL DEFAULT 0 CHECK(version_no >= 0),
    provider TEXT NOT NULL DEFAULT '',
    model TEXT NOT NULL DEFAULT '',
    input_sha256 TEXT NOT NULL,
    overall_score REAL CHECK(overall_score IS NULL OR (overall_score >= 0 AND overall_score <= 100)),
    summary TEXT NOT NULL DEFAULT '',
    dimensions_json TEXT NOT NULL DEFAULT '{}',
    findings_json TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'PENDING_REVIEW'
        CHECK(status IN ('PENDING_REVIEW','APPROVED','REJECTED','FAILED')),
    error_text TEXT NOT NULL DEFAULT '',
    reviewer_note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    reviewed_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_critic_reviews_manuscript
ON critic_reviews(manuscript_id, section_key, version_no DESC, created_at DESC);

CREATE TABLE IF NOT EXISTS critic_findings (
    id TEXT PRIMARY KEY,
    review_id TEXT NOT NULL REFERENCES critic_reviews(id) ON DELETE CASCADE,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    manuscript_id TEXT NOT NULL REFERENCES manuscripts(id) ON DELETE CASCADE,
    section_id TEXT REFERENCES manuscript_sections(id) ON DELETE SET NULL,
    section_key TEXT NOT NULL DEFAULT '',
    paragraph_index INTEGER NOT NULL DEFAULT 0,
    paragraph_text TEXT NOT NULL DEFAULT '',
    quote TEXT NOT NULL DEFAULT '',
    category TEXT NOT NULL DEFAULT 'OTHER',
    severity TEXT NOT NULL DEFAULT 'MEDIUM'
        CHECK(severity IN ('LOW','MEDIUM','HIGH','CRITICAL')),
    rationale TEXT NOT NULL DEFAULT '',
    recommendation TEXT NOT NULL DEFAULT '',
    evidence_json TEXT NOT NULL DEFAULT '[]',
    confidence REAL NOT NULL DEFAULT 0.0 CHECK(confidence >= 0 AND confidence <= 1),
    grounding_status TEXT NOT NULL DEFAULT 'UNVERIFIED'
        CHECK(grounding_status IN ('GROUNDED','FAILED','UNVERIFIED')),
    status TEXT NOT NULL DEFAULT 'OPEN'
        CHECK(status IN ('OPEN','ACCEPTED','REJECTED','RESOLVED')),
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_critic_findings_review
ON critic_findings(review_id, grounding_status, severity);

CREATE TABLE IF NOT EXISTS revision_tasks (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    manuscript_id TEXT NOT NULL REFERENCES manuscripts(id) ON DELETE CASCADE,
    finding_id TEXT REFERENCES critic_findings(id) ON DELETE SET NULL,
    annotation_id TEXT REFERENCES mentor_annotations(id) ON DELETE SET NULL,
    section_id TEXT REFERENCES manuscript_sections(id) ON DELETE SET NULL,
    section_key TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    priority TEXT NOT NULL DEFAULT 'MEDIUM'
        CHECK(priority IN ('LOW','MEDIUM','HIGH','CRITICAL')),
    status TEXT NOT NULL DEFAULT 'PROPOSED'
        CHECK(status IN ('PROPOSED','OPEN','IN_PROGRESS','NEEDS_REVIEW','RESOLVED','REJECTED','REOPENED')),
    source_version_no INTEGER NOT NULL DEFAULT 0,
    target_version_no INTEGER,
    resolution_note TEXT NOT NULL DEFAULT '',
    revised_content_sha256 TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    completed_at TEXT,
    UNIQUE(finding_id)
);
CREATE INDEX IF NOT EXISTS idx_revision_tasks_project
ON revision_tasks(project_id, manuscript_id, status, priority, created_at DESC);

CREATE TABLE IF NOT EXISTS manuscript_score_snapshots (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    manuscript_id TEXT NOT NULL REFERENCES manuscripts(id) ON DELETE CASCADE,
    version_no INTEGER NOT NULL CHECK(version_no > 0),
    review_id TEXT REFERENCES critic_reviews(id) ON DELETE SET NULL,
    overall_score REAL NOT NULL CHECK(overall_score >= 0 AND overall_score <= 100),
    rubric_json TEXT NOT NULL DEFAULT '{}',
    dimensions_json TEXT NOT NULL DEFAULT '{}',
    evaluator TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_manuscript_scores_history
ON manuscript_score_snapshots(manuscript_id, version_no DESC, created_at DESC);

CREATE TABLE IF NOT EXISTS feedback_dataset_examples (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    manuscript_id TEXT NOT NULL REFERENCES manuscripts(id) ON DELETE CASCADE,
    source_type TEXT NOT NULL,
    source_record_id TEXT NOT NULL,
    section_key TEXT NOT NULL DEFAULT '',
    input_text TEXT NOT NULL,
    target_text TEXT NOT NULL,
    label_json TEXT NOT NULL DEFAULT '{}',
    provenance_json TEXT NOT NULL DEFAULT '{}',
    quality_status TEXT NOT NULL DEFAULT 'PENDING'
        CHECK(quality_status IN ('PENDING','APPROVED','REJECTED')),
    reviewer TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    reviewed_at TEXT,
    UNIQUE(source_type, source_record_id)
);
CREATE INDEX IF NOT EXISTS idx_feedback_dataset_status
ON feedback_dataset_examples(project_id, quality_status, created_at DESC);

-- Shared experience memory for every future ScholarRSI phase (P3-P11).
CREATE TABLE IF NOT EXISTS experience_records (
    id TEXT PRIMARY KEY,
    project_id TEXT REFERENCES projects(id) ON DELETE SET NULL,
    scope TEXT NOT NULL DEFAULT 'PROJECT' CHECK(scope IN ('PROJECT','GLOBAL')),
    stage TEXT NOT NULL,
    agent_name TEXT NOT NULL DEFAULT '',
    experience_type TEXT NOT NULL,
    title TEXT NOT NULL,
    lesson TEXT NOT NULL,
    context_json TEXT NOT NULL DEFAULT '{}',
    action_json TEXT NOT NULL DEFAULT '{}',
    outcome_json TEXT NOT NULL DEFAULT '{}',
    evidence_json TEXT NOT NULL DEFAULT '[]',
    confidence REAL NOT NULL DEFAULT 0.5 CHECK(confidence >= 0 AND confidence <= 1),
    quality_status TEXT NOT NULL DEFAULT 'PENDING'
        CHECK(quality_status IN ('PENDING','APPROVED','REJECTED')),
    sharing_scope TEXT NOT NULL DEFAULT 'PROJECT_ONLY'
        CHECK(sharing_scope IN ('PROJECT_ONLY','GLOBAL_CANDIDATE','GLOBAL_APPROVED')),
    source_entity_type TEXT NOT NULL DEFAULT '',
    source_entity_id TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    reviewed_at TEXT,
    reviewed_by TEXT NOT NULL DEFAULT '',
    CHECK((scope='PROJECT' AND project_id IS NOT NULL) OR scope='GLOBAL')
);
CREATE INDEX IF NOT EXISTS idx_experience_project_type
ON experience_records(project_id, experience_type, quality_status, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_experience_global
ON experience_records(scope, sharing_scope, quality_status, created_at DESC);
CREATE UNIQUE INDEX IF NOT EXISTS idx_experience_source_entity
ON experience_records(source_entity_type, source_entity_id)
WHERE source_entity_type <> '' AND source_entity_id <> '';

CREATE TABLE IF NOT EXISTS agent_execution_traces (
    id TEXT PRIMARY KEY,
    project_id TEXT REFERENCES projects(id) ON DELETE SET NULL,
    stage TEXT NOT NULL,
    agent_name TEXT NOT NULL,
    provider TEXT NOT NULL DEFAULT '',
    model TEXT NOT NULL DEFAULT '',
    prompt_version TEXT NOT NULL DEFAULT '',
    workflow_version TEXT NOT NULL DEFAULT '',
    input_sha256 TEXT NOT NULL DEFAULT '',
    output_sha256 TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL,
    metrics_json TEXT NOT NULL DEFAULT '{}',
    error_json TEXT NOT NULL DEFAULT '{}',
    started_at TEXT NOT NULL,
    completed_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_agent_traces_project
ON agent_execution_traces(project_id, stage, started_at DESC);

CREATE TABLE IF NOT EXISTS evolution_candidates (
    id TEXT PRIMARY KEY,
    project_id TEXT REFERENCES projects(id) ON DELETE SET NULL,
    candidate_type TEXT NOT NULL
        CHECK(candidate_type IN ('PROMPT','WORKFLOW','EVALUATOR','MODEL','ARCHITECTURE','POLICY')),
    target_key TEXT NOT NULL,
    baseline_version TEXT NOT NULL DEFAULT '',
    candidate_version TEXT NOT NULL DEFAULT '',
    change_json TEXT NOT NULL DEFAULT '{}',
    rationale TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'DRAFT'
        CHECK(status IN ('DRAFT','PENDING_EVALUATION','APPROVED','REJECTED','RELEASED','ROLLED_BACK')),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_evolution_candidates_status
ON evolution_candidates(status, candidate_type, created_at DESC);

CREATE TABLE IF NOT EXISTS evolution_evaluations (
    id TEXT PRIMARY KEY,
    candidate_id TEXT NOT NULL REFERENCES evolution_candidates(id) ON DELETE CASCADE,
    evaluator TEXT NOT NULL,
    suite_name TEXT NOT NULL,
    baseline_metrics_json TEXT NOT NULL DEFAULT '{}',
    candidate_metrics_json TEXT NOT NULL DEFAULT '{}',
    decision TEXT NOT NULL CHECK(decision IN ('PASS','FAIL','INCONCLUSIVE')),
    evidence_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_evolution_evaluations_candidate
ON evolution_evaluations(candidate_id, created_at DESC);

CREATE TABLE IF NOT EXISTS system_release_versions (
    id TEXT PRIMARY KEY,
    version_tag TEXT NOT NULL UNIQUE,
    status TEXT NOT NULL DEFAULT 'CANDIDATE'
        CHECK(status IN ('CANDIDATE','APPROVED','ACTIVE','SUPERSEDED','ROLLED_BACK')),
    manifest_json TEXT NOT NULL DEFAULT '{}',
    metrics_json TEXT NOT NULL DEFAULT '{}',
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    approved_at TEXT,
    activated_at TEXT,
    rolled_back_at TEXT
);

-- Database-level project isolation for P8 records.
CREATE TRIGGER IF NOT EXISTS trg_mentor_annotation_project_insert
BEFORE INSERT ON mentor_annotations
WHEN (SELECT project_id FROM manuscripts WHERE id=NEW.manuscript_id) IS NULL
  OR (SELECT project_id FROM manuscripts WHERE id=NEW.manuscript_id) != NEW.project_id
BEGIN SELECT RAISE(ABORT, 'mentor annotation project mismatch'); END;

CREATE TRIGGER IF NOT EXISTS trg_critic_review_project_insert
BEFORE INSERT ON critic_reviews
WHEN (SELECT project_id FROM manuscripts WHERE id=NEW.manuscript_id) IS NULL
  OR (SELECT project_id FROM manuscripts WHERE id=NEW.manuscript_id) != NEW.project_id
BEGIN SELECT RAISE(ABORT, 'critic review project mismatch'); END;

CREATE TRIGGER IF NOT EXISTS trg_revision_task_project_insert
BEFORE INSERT ON revision_tasks
WHEN (SELECT project_id FROM manuscripts WHERE id=NEW.manuscript_id) IS NULL
  OR (SELECT project_id FROM manuscripts WHERE id=NEW.manuscript_id) != NEW.project_id
BEGIN SELECT RAISE(ABORT, 'revision task project mismatch'); END;

CREATE TRIGGER IF NOT EXISTS trg_feedback_example_project_insert
BEFORE INSERT ON feedback_dataset_examples
WHEN (SELECT project_id FROM manuscripts WHERE id=NEW.manuscript_id) IS NULL
  OR (SELECT project_id FROM manuscripts WHERE id=NEW.manuscript_id) != NEW.project_id
BEGIN SELECT RAISE(ABORT, 'feedback example project mismatch'); END;
"""
