"""Persistence and retrieval queries for P4 RAG.

The repository owns all SQL. FTS5 is an optional derived index; the canonical
chunk and embedding records always remain in ordinary SQLite tables.
"""

from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timezone
from typing import Any


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _decode_chunk(row) -> dict:
    item = dict(row)
    try:
        item["locator"] = json.loads(item.pop("locator_json", "{}") or "{}")
    except (TypeError, json.JSONDecodeError):
        item["locator"] = {}
    return item


class RAGRepository:
    def __init__(self, database):
        self.db = database
        self._fts_available = self._ensure_fts()

    def _ensure_fts(self) -> bool:
        try:
            with self.db.transaction() as conn:
                conn.execute(
                    """
                    CREATE VIRTUAL TABLE IF NOT EXISTS literature_chunks_fts
                    USING fts5(
                        chunk_id UNINDEXED,
                        project_id UNINDEXED,
                        source_id UNINDEXED,
                        title,
                        heading,
                        search_text,
                        content,
                        tokenize='unicode61'
                    )
                    """
                )
                fts_count = conn.execute(
                    "SELECT COUNT(*) FROM literature_chunks_fts"
                ).fetchone()[0]
                chunk_count = conn.execute(
                    "SELECT COUNT(*) FROM literature_chunks"
                ).fetchone()[0]
                if fts_count != chunk_count:
                    conn.execute("DELETE FROM literature_chunks_fts")
                    conn.execute(
                        """
                        INSERT INTO literature_chunks_fts(
                            chunk_id,project_id,source_id,title,heading,search_text,content
                        )
                        SELECT c.id,c.project_id,c.source_id,s.title,c.heading,
                               c.search_text,c.content
                        FROM literature_chunks c
                        JOIN literature_sources s ON s.id=c.source_id
                        """
                    )
            return True
        except sqlite3.OperationalError:
            return False

    def create_index_run(
        self, *, project_id: str, source_id: str, parse_run_id: str,
        chunker_version: str, chunk_size: int, overlap: int,
        embedding_provider: str = "none", embedding_model: str = "",
    ) -> str:
        run_id = str(uuid.uuid4())
        with self.db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO retrieval_index_runs(
                    id,project_id,source_id,parse_run_id,chunker_version,
                    chunk_size,overlap,embedding_provider,embedding_model,
                    status,created_at
                ) VALUES(?,?,?,?,?,?,?,?,?,'RUNNING',?)
                """,
                (
                    run_id, project_id, source_id, parse_run_id, chunker_version,
                    int(chunk_size), int(overlap), embedding_provider,
                    embedding_model, _now(),
                ),
            )
        return run_id

    def find_completed_index_run(
        self, *, source_id: str, parse_run_id: str, chunker_version: str,
        chunk_size: int, overlap: int, embedding_provider: str,
        embedding_model: str,
    ) -> dict | None:
        with self.db.read() as conn:
            row = conn.execute(
                """
                SELECT * FROM retrieval_index_runs
                WHERE source_id=? AND parse_run_id=? AND chunker_version=?
                  AND chunk_size=? AND overlap=? AND embedding_provider=?
                  AND embedding_model=? AND status='COMPLETED'
                ORDER BY created_at DESC,id DESC LIMIT 1
                """,
                (
                    source_id, parse_run_id, chunker_version, chunk_size,
                    overlap, embedding_provider, embedding_model,
                ),
            ).fetchone()
            return dict(row) if row else None

    def complete_index_run(
        self, run_id: str, *, chunks: list[dict], embeddings: list[dict],
    ) -> dict:
        stamp = _now()
        with self.db.transaction() as conn:
            run = conn.execute(
                "SELECT * FROM retrieval_index_runs WHERE id=? AND status='RUNNING'",
                (run_id,),
            ).fetchone()
            if run is None:
                raise ValueError("索引运行不存在或已结束")
            for chunk in chunks:
                conn.execute(
                    """
                    INSERT INTO literature_chunks(
                        id,index_run_id,project_id,source_id,parse_run_id,section_id,
                        chunk_index,heading,section_type,content,content_hash,
                        char_start,char_end,page_start,page_end,locator_json,
                        search_text,created_at
                    ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                    """,
                    (
                        chunk["id"], run_id, run["project_id"], run["source_id"],
                        run["parse_run_id"], chunk["section_id"], chunk["chunk_index"],
                        chunk["heading"], chunk["section_type"], chunk["content"],
                        chunk["content_hash"], chunk["char_start"], chunk["char_end"],
                        chunk.get("page_start"), chunk.get("page_end"),
                        _json(chunk.get("locator", {})), chunk["search_text"], stamp,
                    ),
                )
            for item in embeddings:
                conn.execute(
                    """
                    INSERT INTO retrieval_embeddings(
                        id,chunk_id,provider,model,dimensions,vector_json,
                        vector_sha256,created_at
                    ) VALUES(?,?,?,?,?,?,?,?)
                    """,
                    (
                        str(uuid.uuid4()), item["chunk_id"], item["provider"],
                        item["model"], item["dimensions"], _json(item["vector"]),
                        item["vector_sha256"], stamp,
                    ),
                )
            conn.execute(
                """
                UPDATE retrieval_index_runs
                SET status='COMPLETED',chunk_count=?,completed_at=?
                WHERE id=?
                """,
                (len(chunks), stamp, run_id),
            )
            if self._fts_available:
                for chunk in chunks:
                    conn.execute(
                        """
                        INSERT INTO literature_chunks_fts(
                            chunk_id,project_id,source_id,title,heading,search_text,content
                        ) VALUES(?,?,?,?,?,?,?)
                        """,
                        (
                            chunk["id"], run["project_id"], run["source_id"],
                            chunk["source_title"], chunk["heading"],
                            chunk["search_text"], chunk["content"],
                        ),
                    )
        return self.get_index_run(run_id)

    def fail_index_run(self, run_id: str, error_text: str) -> None:
        with self.db.transaction() as conn:
            conn.execute(
                """
                UPDATE retrieval_index_runs
                SET status='FAILED',error_text=?,completed_at=?
                WHERE id=? AND status='RUNNING'
                """,
                (str(error_text)[:4000], _now(), run_id),
            )

    def get_index_run(self, run_id: str) -> dict | None:
        with self.db.read() as conn:
            row = conn.execute(
                "SELECT * FROM retrieval_index_runs WHERE id=?", (run_id,)
            ).fetchone()
            return dict(row) if row else None

    def list_parsed_sources(self, project_id: str) -> list[dict]:
        with self.db.read() as conn:
            rows = conn.execute(
                """
                SELECT s.id,s.project_id,s.title,s.doi,s.publication_year,
                       pr.id AS parse_run_id,pr.started_at AS parsed_at
                FROM literature_sources s
                JOIN literature_parse_runs pr ON pr.source_id=s.id
                WHERE s.project_id=? AND s.archived_at IS NULL AND pr.status='PARSED'
                  AND pr.id=(
                    SELECT pr2.id FROM literature_parse_runs pr2
                    WHERE pr2.source_id=s.id AND pr2.status='PARSED'
                    ORDER BY pr2.started_at DESC,pr2.id DESC LIMIT 1
                  )
                ORDER BY s.title COLLATE NOCASE
                """,
                (project_id,),
            ).fetchall()
            return [dict(row) for row in rows]

    def latest_completed_index_runs(self, project_id: str) -> list[dict]:
        with self.db.read() as conn:
            rows = conn.execute(
                """
                SELECT ir.* FROM retrieval_index_runs ir
                JOIN literature_sources s ON s.id=ir.source_id
                WHERE ir.project_id=? AND ir.status='COMPLETED'
                  AND s.archived_at IS NULL
                  AND ir.parse_run_id=(
                    SELECT pr.id FROM literature_parse_runs pr
                    WHERE pr.source_id=ir.source_id AND pr.status='PARSED'
                    ORDER BY pr.started_at DESC,pr.id DESC LIMIT 1
                  )
                  AND ir.id=(
                    SELECT ir2.id FROM retrieval_index_runs ir2
                    WHERE ir2.source_id=ir.source_id
                      AND ir2.parse_run_id=ir.parse_run_id
                      AND ir2.status='COMPLETED'
                    ORDER BY ir2.created_at DESC,ir2.id DESC LIMIT 1
                  )
                ORDER BY ir.created_at DESC
                """,
                (project_id,),
            ).fetchall()
            return [dict(row) for row in rows]

    def index_status(self, project_id: str) -> dict:
        runs = self.latest_completed_index_runs(project_id)
        chunks = sum(int(item["chunk_count"]) for item in runs)
        with self.db.read() as conn:
            vector_chunks = conn.execute(
                """
                SELECT COUNT(DISTINCT c.id)
                FROM literature_chunks c
                JOIN retrieval_embeddings e ON e.chunk_id=c.id
                JOIN retrieval_index_runs ir ON ir.id=c.index_run_id
                JOIN literature_sources s ON s.id=c.source_id
                WHERE c.project_id=? AND ir.status='COMPLETED'
                  AND s.archived_at IS NULL
                  AND c.parse_run_id=(
                    SELECT pr.id FROM literature_parse_runs pr
                    WHERE pr.source_id=c.source_id AND pr.status='PARSED'
                    ORDER BY pr.started_at DESC,pr.id DESC LIMIT 1
                  )
                  AND c.index_run_id=(
                    SELECT ir2.id FROM retrieval_index_runs ir2
                    WHERE ir2.source_id=c.source_id
                      AND ir2.parse_run_id=c.parse_run_id
                      AND ir2.status='COMPLETED'
                    ORDER BY ir2.created_at DESC,ir2.id DESC LIMIT 1
                  )
                """,
                (project_id,),
            ).fetchone()[0]
        return {
            "indexed_sources": len(runs),
            "chunks": chunks,
            "vector_chunks": int(vector_chunks),
            "fts5_available": self._fts_available,
            "runs": runs,
        }

    def save_synthesis(
        self, *, project_id: str, query: str, llm_provider: str,
        llm_model: str, retrieval_mode: str, result: dict,
    ) -> str:
        synthesis_id = str(uuid.uuid4())
        stamp = _now()
        evidence_packet = result.get("evidence_packet", {})
        with self.db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO rag_synthesis_runs(
                    id,project_id,query,llm_provider,llm_model,retrieval_mode,
                    status,result_json,evidence_packet_json,created_at
                ) VALUES(?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    synthesis_id, project_id, query, llm_provider, llm_model,
                    retrieval_mode, result.get(
                        "status", "MODEL_SYNTHESIS_PENDING_HUMAN_REVIEW"
                    ),
                    _json(result), _json(evidence_packet), stamp,
                ),
            )
        return synthesis_id

    def get_synthesis(self, synthesis_id: str) -> dict | None:
        with self.db.read() as conn:
            row = conn.execute(
                "SELECT * FROM rag_synthesis_runs WHERE id=?", (synthesis_id,)
            ).fetchone()
            if row is None:
                return None
            item = dict(row)
            try:
                item["result"] = json.loads(item.pop("result_json"))
            except (TypeError, json.JSONDecodeError):
                item["result"] = {}
            try:
                item["evidence_packet"] = json.loads(
                    item.pop("evidence_packet_json")
                )
            except (TypeError, json.JSONDecodeError):
                item["evidence_packet"] = {}
            return item

    def list_syntheses(self, project_id: str, limit: int = 100) -> list[dict]:
        with self.db.read() as conn:
            rows = conn.execute(
                """
                SELECT id,project_id,query,llm_provider,llm_model,retrieval_mode,
                       status,created_at
                FROM rag_synthesis_runs
                WHERE project_id=?
                ORDER BY created_at DESC,id DESC LIMIT ?
                """,
                (project_id, max(1, min(int(limit), 500))),
            ).fetchall()
            return [dict(row) for row in rows]

    @staticmethod
    def _active_chunk_filter() -> str:
        return """
        c.parse_run_id=(
            SELECT pr.id FROM literature_parse_runs pr
            WHERE pr.source_id=c.source_id AND pr.status='PARSED'
            ORDER BY pr.started_at DESC,pr.id DESC LIMIT 1
        )
        AND c.index_run_id=(
            SELECT ir2.id FROM retrieval_index_runs ir2
            WHERE ir2.source_id=c.source_id
              AND ir2.parse_run_id=c.parse_run_id
              AND ir2.status='COMPLETED'
            ORDER BY ir2.created_at DESC,ir2.id DESC LIMIT 1
        )
        """

    def lexical_search(
        self, project_id: str, match_query: str, terms: list[str], limit: int = 40,
    ) -> list[dict]:
        if not project_id or not terms:
            return []
        if self._fts_available and match_query:
            try:
                with self.db.read() as conn:
                    rows = conn.execute(
                        f"""
                        SELECT c.*,s.title AS source_title,s.doi AS source_doi,
                               s.publication_year, bm25(literature_chunks_fts) AS raw_rank
                        FROM literature_chunks_fts
                        JOIN literature_chunks c
                          ON c.id=literature_chunks_fts.chunk_id
                        JOIN literature_sources s ON s.id=c.source_id
                        WHERE literature_chunks_fts MATCH ?
                          AND c.project_id=? AND s.archived_at IS NULL
                          AND {self._active_chunk_filter()}
                        ORDER BY raw_rank ASC LIMIT ?
                        """,
                        (match_query, project_id, max(1, min(int(limit), 500))),
                    ).fetchall()
                result = []
                for rank, row in enumerate(rows, 1):
                    item = _decode_chunk(row)
                    item["lexical_rank"] = rank
                    item["lexical_raw_score"] = float(row["raw_rank"])
                    result.append(item)
                return result
            except sqlite3.OperationalError:
                # Malformed MATCH syntax or a SQLite build without working FTS5:
                # fall back to parameterized LIKE queries below.
                pass

        conditions = " OR ".join(
            "(c.content LIKE ? OR c.heading LIKE ? OR s.title LIKE ?)"
            for _ in terms
        )
        params: list[Any] = []
        for term in terms:
            pattern = f"%{term}%"
            params.extend([pattern, pattern, pattern])
        params.append(project_id)
        with self.db.read() as conn:
            rows = conn.execute(
                f"""
                SELECT c.*,s.title AS source_title,s.doi AS source_doi,
                       s.publication_year
                FROM literature_chunks c
                JOIN literature_sources s ON s.id=c.source_id
                WHERE ({conditions}) AND c.project_id=?
                  AND s.archived_at IS NULL
                  AND {self._active_chunk_filter()}
                LIMIT 5000
                """,
                params,
            ).fetchall()
        scored = []
        for row in rows:
            item = _decode_chunk(row)
            searchable = " ".join(
                [item["content"], item["heading"], item["source_title"]]
            ).casefold()
            matched = sum(1 for term in terms if term.casefold() in searchable)
            if matched:
                item["lexical_raw_score"] = matched / len(terms)
                scored.append(item)
        scored.sort(key=lambda item: (-item["lexical_raw_score"], item["source_title"]))
        for rank, item in enumerate(scored[:limit], 1):
            item["lexical_rank"] = rank
        return scored[:limit]

    def vector_candidates(
        self, project_id: str, provider: str, model: str, limit: int = 20000,
    ) -> list[dict]:
        with self.db.read() as conn:
            rows = conn.execute(
                f"""
                SELECT c.*,s.title AS source_title,s.doi AS source_doi,
                       s.publication_year,e.vector_json,e.dimensions,
                       e.provider AS embedding_provider,e.model AS embedding_model
                FROM literature_chunks c
                JOIN literature_sources s ON s.id=c.source_id
                JOIN retrieval_embeddings e ON e.chunk_id=c.id
                WHERE c.project_id=? AND s.archived_at IS NULL
                  AND e.provider=? AND e.model=?
                  AND {self._active_chunk_filter()}
                  AND c.index_run_id=(
                    SELECT ir2.id FROM retrieval_index_runs ir2
                    WHERE ir2.source_id=c.source_id
                      AND ir2.parse_run_id=c.parse_run_id
                      AND ir2.status='COMPLETED'
                    ORDER BY ir2.created_at DESC,ir2.id DESC LIMIT 1
                  )
                LIMIT ?
                """,
                (
                    project_id, provider, model,
                    max(1, min(int(limit), 100000)),
                ),
            ).fetchall()
            result = []
            for row in rows:
                item = _decode_chunk(row)
                try:
                    item["vector"] = json.loads(item.pop("vector_json"))
                except (TypeError, json.JSONDecodeError):
                    item["vector"] = []
                result.append(item)
            return result
