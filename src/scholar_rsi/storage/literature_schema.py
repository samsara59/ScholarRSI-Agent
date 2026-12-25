"""Additive SQLite schema for ScholarRSI P3 Literature Factory."""

P3_SCHEMA_SQL = r"""
CREATE TABLE IF NOT EXISTS literature_sources (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    source_kind TEXT NOT NULL CHECK(source_kind IN (
        'PAPER','THESIS','TECHNICAL_REPORT','PREPRINT','WEBPAGE','CODE_REPOSITORY'
    )),
    title TEXT NOT NULL,
    authors_json TEXT NOT NULL DEFAULT '[]',
    publication TEXT NOT NULL DEFAULT '',
    publication_year INTEGER,
    doi TEXT NOT NULL DEFAULT '',
    url TEXT NOT NULL DEFAULT '',
    abstract TEXT NOT NULL DEFAULT '',
    language TEXT NOT NULL DEFAULT '',
    metadata_json TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL DEFAULT 'REGISTERED',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    archived_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_literature_sources_project
ON literature_sources(project_id, status, updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_literature_sources_doi
ON literature_sources(lower(doi)) WHERE doi <> '';
CREATE INDEX IF NOT EXISTS idx_literature_sources_kind
ON literature_sources(project_id, source_kind, created_at DESC);

CREATE TABLE IF NOT EXISTS literature_assets (
    id TEXT PRIMARY KEY,
    original_name TEXT NOT NULL,
    extension TEXT NOT NULL,
    media_type TEXT NOT NULL DEFAULT 'application/octet-stream',
    size_bytes INTEGER NOT NULL CHECK(size_bytes >= 0),
    sha256 TEXT NOT NULL UNIQUE,
    relative_path TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_literature_assets_name
ON literature_assets(original_name);

CREATE TABLE IF NOT EXISTS literature_source_assets (
    source_id TEXT NOT NULL REFERENCES literature_sources(id) ON DELETE RESTRICT,
    asset_id TEXT NOT NULL REFERENCES literature_assets(id) ON DELETE RESTRICT,
    asset_role TEXT NOT NULL DEFAULT 'ORIGINAL',
    original_name TEXT NOT NULL DEFAULT '',
    extension TEXT NOT NULL DEFAULT '',
    media_type TEXT NOT NULL DEFAULT 'application/octet-stream',
    created_at TEXT NOT NULL,
    PRIMARY KEY(source_id, asset_id)
);
CREATE INDEX IF NOT EXISTS idx_literature_source_assets_asset
ON literature_source_assets(asset_id);

CREATE TABLE IF NOT EXISTS literature_parse_runs (
    id TEXT PRIMARY KEY,
    source_id TEXT NOT NULL REFERENCES literature_sources(id) ON DELETE RESTRICT,
    asset_id TEXT REFERENCES literature_assets(id) ON DELETE RESTRICT,
    parser_name TEXT NOT NULL,
    parser_version TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('PARSING','PARSED','FAILED')),
    metadata_json TEXT NOT NULL DEFAULT '{}',
    error_text TEXT NOT NULL DEFAULT '',
    started_at TEXT NOT NULL,
    finished_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_literature_parse_runs_source
ON literature_parse_runs(source_id, started_at DESC);

CREATE TABLE IF NOT EXISTS literature_sections (
    id TEXT PRIMARY KEY,
    parse_run_id TEXT NOT NULL REFERENCES literature_parse_runs(id) ON DELETE RESTRICT,
    section_index INTEGER NOT NULL,
    heading TEXT NOT NULL DEFAULT '',
    section_type TEXT NOT NULL DEFAULT 'OTHER',
    content TEXT NOT NULL,
    page_start INTEGER,
    page_end INTEGER,
    locator_json TEXT NOT NULL DEFAULT '{}',
    content_hash TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(parse_run_id, section_index)
);
CREATE INDEX IF NOT EXISTS idx_literature_sections_run
ON literature_sections(parse_run_id, section_index);

CREATE TABLE IF NOT EXISTS literature_annotations (
    id TEXT PRIMARY KEY,
    parse_run_id TEXT NOT NULL REFERENCES literature_parse_runs(id) ON DELETE RESTRICT,
    annotation_type TEXT NOT NULL,
    author TEXT NOT NULL DEFAULT '',
    source_date TEXT NOT NULL DEFAULT '',
    comment_text TEXT NOT NULL DEFAULT '',
    quoted_text TEXT NOT NULL DEFAULT '',
    page_number INTEGER,
    location_json TEXT NOT NULL DEFAULT '{}',
    anchor_context TEXT NOT NULL DEFAULT '',
    anchor_confidence REAL NOT NULL DEFAULT 0.0
        CHECK(anchor_confidence >= 0.0 AND anchor_confidence <= 1.0),
    raw_json TEXT NOT NULL DEFAULT '{}',
    review_status TEXT NOT NULL DEFAULT 'PENDING_REVIEW',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_literature_annotations_run
ON literature_annotations(parse_run_id, page_number);

CREATE TABLE IF NOT EXISTS literature_references (
    id TEXT PRIMARY KEY,
    parse_run_id TEXT NOT NULL REFERENCES literature_parse_runs(id) ON DELETE RESTRICT,
    reference_index INTEGER NOT NULL,
    raw_text TEXT NOT NULL,
    doi TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL DEFAULT '',
    authors_json TEXT NOT NULL DEFAULT '[]',
    publication_year INTEGER,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    UNIQUE(parse_run_id, reference_index)
);
CREATE INDEX IF NOT EXISTS idx_literature_references_doi
ON literature_references(lower(doi)) WHERE doi <> '';

CREATE TABLE IF NOT EXISTS knowledge_candidates (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    source_id TEXT NOT NULL REFERENCES literature_sources(id) ON DELETE RESTRICT,
    parse_run_id TEXT NOT NULL REFERENCES literature_parse_runs(id) ON DELETE RESTRICT,
    candidate_type TEXT NOT NULL,
    title TEXT NOT NULL,
    statement TEXT NOT NULL,
    explanation TEXT NOT NULL DEFAULT '',
    confidence REAL NOT NULL DEFAULT 0.0
        CHECK(confidence >= 0.0 AND confidence <= 1.0),
    evidence_json TEXT NOT NULL DEFAULT '[]',
    evidence_verified INTEGER NOT NULL DEFAULT 0 CHECK(evidence_verified IN (0,1)),
    status TEXT NOT NULL DEFAULT 'PENDING_REVIEW'
        CHECK(status IN ('PENDING_REVIEW','APPROVED','REJECTED')),
    extraction_provider TEXT NOT NULL DEFAULT '',
    extraction_model TEXT NOT NULL DEFAULT '',
    prompt_version TEXT NOT NULL DEFAULT '',
    reviewed_by TEXT NOT NULL DEFAULT '',
    review_note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    reviewed_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_knowledge_candidates_project
ON knowledge_candidates(project_id, status, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_knowledge_candidates_source
ON knowledge_candidates(source_id, created_at DESC);

CREATE TABLE IF NOT EXISTS code_repositories (
    source_id TEXT PRIMARY KEY REFERENCES literature_sources(id) ON DELETE RESTRICT,
    owner TEXT NOT NULL,
    repository_name TEXT NOT NULL,
    full_name TEXT NOT NULL,
    html_url TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    default_branch TEXT NOT NULL DEFAULT '',
    stars INTEGER NOT NULL DEFAULT 0,
    forks INTEGER NOT NULL DEFAULT 0,
    license TEXT NOT NULL DEFAULT '',
    topics_json TEXT NOT NULL DEFAULT '[]',
    readme_text TEXT NOT NULL DEFAULT '',
    tree_json TEXT NOT NULL DEFAULT '[]',
    sync_status TEXT NOT NULL DEFAULT 'SYNCED',
    synced_at TEXT,
    last_error TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_code_repositories_full_name
ON code_repositories(full_name);

CREATE TABLE IF NOT EXISTS knowledge_items (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    knowledge_type TEXT NOT NULL,
    title TEXT NOT NULL,
    statement TEXT NOT NULL,
    explanation TEXT NOT NULL DEFAULT '',
    confidence REAL NOT NULL DEFAULT 0.0
        CHECK(confidence >= 0.0 AND confidence <= 1.0),
    status TEXT NOT NULL DEFAULT 'CONFIRMED',
    source_candidate_id TEXT NOT NULL UNIQUE
        REFERENCES knowledge_candidates(id) ON DELETE RESTRICT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    archived_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_knowledge_items_project
ON knowledge_items(project_id, knowledge_type, created_at DESC);

CREATE TABLE IF NOT EXISTS knowledge_evidence (
    knowledge_id TEXT NOT NULL REFERENCES knowledge_items(id) ON DELETE RESTRICT,
    parse_run_id TEXT NOT NULL REFERENCES literature_parse_runs(id) ON DELETE RESTRICT,
    section_id TEXT NOT NULL REFERENCES literature_sections(id) ON DELETE RESTRICT,
    relation_type TEXT NOT NULL DEFAULT 'SUPPORTS',
    quote TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY(knowledge_id, section_id, relation_type)
);
CREATE INDEX IF NOT EXISTS idx_knowledge_evidence_section
ON knowledge_evidence(section_id);

"""
