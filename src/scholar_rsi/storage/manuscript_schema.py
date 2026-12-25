P7_SCHEMA_SQL = r"""
CREATE TABLE IF NOT EXISTS manuscripts (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    title TEXT NOT NULL,
    document_type TEXT NOT NULL CHECK(
        document_type IN (
            'JOURNAL_ARTICLE',
            'CONFERENCE_PAPER',
            'DISSERTATION'
        )
    ),
    target_venue TEXT NOT NULL DEFAULT '',
    language TEXT NOT NULL DEFAULT 'English',
    citation_style TEXT NOT NULL DEFAULT 'numeric',
    profile_json TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL DEFAULT 'DRAFT',
    current_version_no INTEGER NOT NULL DEFAULT 0,
    legacy_migration_key TEXT UNIQUE,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    archived_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_manuscripts_project
ON manuscripts(project_id, updated_at DESC);

CREATE TABLE IF NOT EXISTS manuscript_sections (
    id TEXT PRIMARY KEY,
    manuscript_id TEXT NOT NULL
        REFERENCES manuscripts(id) ON DELETE CASCADE,
    section_key TEXT NOT NULL,
    title TEXT NOT NULL,
    position INTEGER NOT NULL DEFAULT 0,
    content TEXT NOT NULL DEFAULT '',
    current_version_no INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL,
    UNIQUE(manuscript_id, section_key)
);

CREATE INDEX IF NOT EXISTS idx_manuscript_sections_order
ON manuscript_sections(manuscript_id, position);

CREATE TABLE IF NOT EXISTS manuscript_section_versions (
    id TEXT PRIMARY KEY,
    manuscript_id TEXT NOT NULL
        REFERENCES manuscripts(id) ON DELETE CASCADE,
    section_id TEXT NOT NULL
        REFERENCES manuscript_sections(id) ON DELETE CASCADE,
    version_no INTEGER NOT NULL,
    content TEXT NOT NULL,
    content_sha256 TEXT NOT NULL,
    source_type TEXT NOT NULL DEFAULT 'HUMAN',
    change_reason TEXT NOT NULL DEFAULT '',
    legacy_artifact_id TEXT UNIQUE,
    created_at TEXT NOT NULL,
    UNIQUE(section_id, version_no)
);

CREATE INDEX IF NOT EXISTS idx_manuscript_section_versions
ON manuscript_section_versions(section_id, version_no DESC);

CREATE TABLE IF NOT EXISTS manuscript_versions (
    id TEXT PRIMARY KEY,
    manuscript_id TEXT NOT NULL
        REFERENCES manuscripts(id) ON DELETE CASCADE,
    version_no INTEGER NOT NULL,
    snapshot_json TEXT NOT NULL,
    snapshot_sha256 TEXT NOT NULL,
    change_summary TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    UNIQUE(manuscript_id, version_no)
);

CREATE INDEX IF NOT EXISTS idx_manuscript_versions
ON manuscript_versions(manuscript_id, version_no DESC);

CREATE TABLE IF NOT EXISTS manuscript_references (
    id TEXT PRIMARY KEY,
    manuscript_id TEXT NOT NULL
        REFERENCES manuscripts(id) ON DELETE CASCADE,
    citation_key TEXT NOT NULL,
    source_id TEXT NOT NULL
        REFERENCES literature_sources(id) ON DELETE RESTRICT,
    status TEXT NOT NULL DEFAULT 'ACTIVE',
    created_at TEXT NOT NULL,
    UNIQUE(manuscript_id, citation_key),
    UNIQUE(manuscript_id, source_id)
);

CREATE INDEX IF NOT EXISTS idx_manuscript_references
ON manuscript_references(manuscript_id, status);

CREATE TABLE IF NOT EXISTS manuscript_evidence_links (
    id TEXT PRIMARY KEY,
    reference_id TEXT NOT NULL
        REFERENCES manuscript_references(id) ON DELETE CASCADE,
    section_id TEXT NOT NULL
        REFERENCES manuscript_sections(id) ON DELETE CASCADE,
    chunk_id TEXT NOT NULL
        REFERENCES literature_chunks(id) ON DELETE RESTRICT,
    parse_run_id TEXT NOT NULL
        REFERENCES literature_parse_runs(id) ON DELETE RESTRICT,
    heading TEXT NOT NULL DEFAULT '',
    quote TEXT NOT NULL,
    page_start INTEGER,
    page_end INTEGER,
    locator_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    UNIQUE(reference_id, section_id, chunk_id)
);

CREATE INDEX IF NOT EXISTS idx_manuscript_evidence_section
ON manuscript_evidence_links(section_id, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_manuscript_evidence_chunk
ON manuscript_evidence_links(chunk_id);
"""
