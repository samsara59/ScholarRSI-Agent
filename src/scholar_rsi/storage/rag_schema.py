"""Additive SQLite schema for P4 retrieval and evidence-grounded RAG."""

P4_SCHEMA_SQL = r"""
CREATE TABLE IF NOT EXISTS retrieval_index_runs (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    source_id TEXT NOT NULL REFERENCES literature_sources(id) ON DELETE RESTRICT,
    parse_run_id TEXT NOT NULL REFERENCES literature_parse_runs(id) ON DELETE RESTRICT,
    chunker_version TEXT NOT NULL,
    chunk_size INTEGER NOT NULL CHECK(chunk_size >= 100),
    overlap INTEGER NOT NULL CHECK(overlap >= 0 AND overlap < chunk_size),
    embedding_provider TEXT NOT NULL DEFAULT 'none',
    embedding_model TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL CHECK(status IN (
        'RUNNING','COMPLETED','FAILED','SUPERSEDED'
    )),
    chunk_count INTEGER NOT NULL DEFAULT 0 CHECK(chunk_count >= 0),
    error_text TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    completed_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_retrieval_runs_project
ON retrieval_index_runs(project_id, status, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_retrieval_runs_source
ON retrieval_index_runs(source_id, parse_run_id, status, created_at DESC);

CREATE TABLE IF NOT EXISTS literature_chunks (
    id TEXT PRIMARY KEY,
    index_run_id TEXT NOT NULL REFERENCES retrieval_index_runs(id) ON DELETE CASCADE,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    source_id TEXT NOT NULL REFERENCES literature_sources(id) ON DELETE RESTRICT,
    parse_run_id TEXT NOT NULL REFERENCES literature_parse_runs(id) ON DELETE RESTRICT,
    section_id TEXT NOT NULL REFERENCES literature_sections(id) ON DELETE RESTRICT,
    chunk_index INTEGER NOT NULL CHECK(chunk_index >= 0),
    heading TEXT NOT NULL DEFAULT '',
    section_type TEXT NOT NULL DEFAULT 'OTHER',
    content TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    char_start INTEGER NOT NULL CHECK(char_start >= 0),
    char_end INTEGER NOT NULL CHECK(char_end >= char_start),
    page_start INTEGER,
    page_end INTEGER,
    locator_json TEXT NOT NULL DEFAULT '{}',
    search_text TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    UNIQUE(index_run_id, section_id, chunk_index)
);
CREATE INDEX IF NOT EXISTS idx_literature_chunks_project
ON literature_chunks(project_id, source_id, parse_run_id);
CREATE INDEX IF NOT EXISTS idx_literature_chunks_section
ON literature_chunks(section_id, chunk_index);

CREATE TABLE IF NOT EXISTS retrieval_embeddings (
    id TEXT PRIMARY KEY,
    chunk_id TEXT NOT NULL REFERENCES literature_chunks(id) ON DELETE CASCADE,
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    dimensions INTEGER NOT NULL CHECK(dimensions > 0),
    vector_json TEXT NOT NULL,
    vector_sha256 TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(chunk_id, provider, model)
);
CREATE INDEX IF NOT EXISTS idx_retrieval_embeddings_model
ON retrieval_embeddings(provider, model, dimensions);


CREATE TABLE IF NOT EXISTS rag_synthesis_runs (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE RESTRICT,
    query TEXT NOT NULL,
    llm_provider TEXT NOT NULL,
    llm_model TEXT NOT NULL,
    retrieval_mode TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'MODEL_SYNTHESIS_PENDING_HUMAN_REVIEW',
    result_json TEXT NOT NULL,
    evidence_packet_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_rag_synthesis_project
ON rag_synthesis_runs(project_id, created_at DESC);

"""
