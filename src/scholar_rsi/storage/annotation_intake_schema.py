"""Additive P3-to-P8 human annotation intake queue schema (v9)."""

ANNOTATION_INTAKE_SCHEMA_SQL = r"""
CREATE TABLE IF NOT EXISTS annotation_intake_queue (
 id TEXT PRIMARY KEY,
 project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
 source_id TEXT NOT NULL REFERENCES literature_sources(id) ON DELETE RESTRICT,
 parse_run_id TEXT NOT NULL REFERENCES literature_parse_runs(id) ON DELETE RESTRICT,
 p3_annotation_id TEXT NOT NULL UNIQUE REFERENCES literature_annotations(id) ON DELETE RESTRICT,
 source_title TEXT NOT NULL DEFAULT '', source_file_name TEXT NOT NULL DEFAULT '',
 source_sha256 TEXT NOT NULL DEFAULT '', source_asset_relative_path TEXT NOT NULL DEFAULT '', annotation_type TEXT NOT NULL DEFAULT '',
 author TEXT NOT NULL DEFAULT '', source_date TEXT NOT NULL DEFAULT '',
 comment_text TEXT NOT NULL, quoted_text TEXT NOT NULL DEFAULT '',
 page_number INTEGER, location_json TEXT NOT NULL DEFAULT '{}',
 anchor_context TEXT NOT NULL DEFAULT '', anchor_confidence REAL NOT NULL DEFAULT 0.0,
 raw_json TEXT NOT NULL DEFAULT '{}',
 status TEXT NOT NULL DEFAULT 'PENDING' CHECK(status IN ('PENDING','CONFIRMED','REJECTED')),
 target_manuscript_id TEXT REFERENCES manuscripts(id) ON DELETE SET NULL,
 mentor_annotation_id TEXT UNIQUE REFERENCES mentor_annotations(id) ON DELETE SET NULL,
 reviewer TEXT NOT NULL DEFAULT '', review_note TEXT NOT NULL DEFAULT '',
 created_at TEXT NOT NULL, updated_at TEXT NOT NULL, reviewed_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_annotation_intake_project_status
 ON annotation_intake_queue(project_id,status,created_at DESC);
"""
