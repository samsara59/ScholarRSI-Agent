"""P3 repositories for project-scoped literature and research knowledge."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import Any

from .database import Database


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _id() -> str:
    return uuid.uuid4().hex


def _dump(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _load(value: str | None, default):
    try:
        return json.loads(value) if value else default
    except (TypeError, json.JSONDecodeError):
        return default


def _dict(row):
    return dict(row) if row is not None else None


class LiteratureRepository:
    """All P3 SQL is isolated here; UI and services never issue SQL directly."""

    def __init__(self, database: Database):
        self.db = database

    def register_file_source(
        self, *, project_id: str, source_kind: str, title: str,
        original_name: str, extension: str, media_type: str,
        size_bytes: int, sha256: str, relative_path: str,
        metadata: dict | None = None,
    ) -> dict:
        if not project_id or not title.strip() or not sha256:
            raise ValueError("项目、标题和 SHA256 均为必填项")
        stamp = _now()
        with self.db.transaction() as conn:
            project = conn.execute(
                "SELECT id FROM projects WHERE id=? AND status='ACTIVE' AND archived_at IS NULL",
                (project_id,),
            ).fetchone()
            if project is None:
                raise KeyError(f"活动项目不存在：{project_id}")

            duplicate = conn.execute(
                """
                SELECT s.*, a.id AS asset_id, a.relative_path, a.sha256,
                       sa.original_name, sa.extension, a.size_bytes
                FROM literature_sources s
                JOIN literature_source_assets sa ON sa.source_id=s.id
                JOIN literature_assets a ON a.id=sa.asset_id
                WHERE s.project_id=? AND a.sha256=? AND s.archived_at IS NULL
                LIMIT 1
                """,
                (project_id, sha256),
            ).fetchone()
            if duplicate:
                result = dict(duplicate)
                result["created"] = False
                return result

            asset = conn.execute(
                "SELECT * FROM literature_assets WHERE sha256=?",
                (sha256,),
            ).fetchone()
            if asset is None:
                asset_id = _id()
                conn.execute(
                    """
                    INSERT INTO literature_assets(
                        id, original_name, extension, media_type, size_bytes,
                        sha256, relative_path, created_at
                    ) VALUES(?,?,?,?,?,?,?,?)
                    """,
                    (
                        asset_id, original_name, extension, media_type,
                        int(size_bytes), sha256, relative_path, stamp,
                    ),
                )
                asset = conn.execute(
                    "SELECT * FROM literature_assets WHERE id=?", (asset_id,)
                ).fetchone()
            else:
                asset_id = asset["id"]

            source_id = _id()
            conn.execute(
                """
                INSERT INTO literature_sources(
                    id, project_id, source_kind, title, metadata_json,
                    status, created_at, updated_at
                ) VALUES(?,?,?,?,?,'REGISTERED',?,?)
                """,
                (
                    source_id, project_id, source_kind, title.strip(),
                    _dump(metadata or {}), stamp, stamp,
                ),
            )
            conn.execute(
                """
                INSERT INTO literature_source_assets(
                    source_id,asset_id,asset_role,original_name,extension,media_type,created_at
                ) VALUES(?,?,'ORIGINAL',?,?,?,?)
                """,
                (source_id, asset_id, original_name, extension, media_type, stamp),
            )
            conn.execute(
                """
                INSERT INTO events(
                    id,project_id,event_type,entity_type,entity_id,payload_json,created_at
                ) VALUES(?,?,?,?,?,?,?)
                """,
                (
                    _id(), project_id, "LITERATURE_SOURCE_IMPORTED",
                    "literature_source", source_id,
                    _dump({"title": title, "sha256": sha256, "extension": extension}),
                    stamp,
                ),
            )
            row = conn.execute(
                """
                SELECT s.*, a.id AS asset_id, a.relative_path, a.sha256,
                       sa.original_name, sa.extension, a.size_bytes
                FROM literature_sources s
                JOIN literature_source_assets sa ON sa.source_id=s.id
                JOIN literature_assets a ON a.id=sa.asset_id
                WHERE s.id=?
                """,
                (source_id,),
            ).fetchone()
            result = dict(row)
            result["created"] = True
            return result

    def create_source(
        self, *, project_id: str, source_kind: str, title: str,
        url: str = "", doi: str = "", abstract: str = "",
        authors: list | None = None, publication: str = "",
        publication_year: int | None = None, metadata: dict | None = None,
    ) -> dict:
        if not project_id or not title.strip():
            raise ValueError("项目和标题不能为空")
        stamp = _now()
        with self.db.transaction() as conn:
            project = conn.execute(
                "SELECT id FROM projects WHERE id=? AND status='ACTIVE' AND archived_at IS NULL",
                (project_id,),
            ).fetchone()
            if project is None:
                raise KeyError(f"活动项目不存在：{project_id}")
            if url:
                existing = conn.execute(
                    """
                    SELECT * FROM literature_sources
                    WHERE project_id=? AND url=? AND archived_at IS NULL
                    ORDER BY created_at DESC LIMIT 1
                    """,
                    (project_id, url),
                ).fetchone()
                if existing:
                    return self._decode_source(existing)
            source_id = _id()
            conn.execute(
                """
                INSERT INTO literature_sources(
                    id,project_id,source_kind,title,authors_json,publication,
                    publication_year,doi,url,abstract,metadata_json,status,
                    created_at,updated_at
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?,'REGISTERED',?,?)
                """,
                (
                    source_id, project_id, source_kind, title.strip(),
                    _dump(authors or []), publication, publication_year,
                    doi, url, abstract, _dump(metadata or {}), stamp, stamp,
                ),
            )
            conn.execute(
                """
                INSERT INTO events(
                    id,project_id,event_type,entity_type,entity_id,payload_json,created_at
                ) VALUES(?,?,?,?,?,?,?)
                """,
                (
                    _id(), project_id, "LITERATURE_SOURCE_CREATED",
                    "literature_source", source_id,
                    _dump({"source_kind": source_kind, "title": title, "url": url}),
                    stamp,
                ),
            )
        return self.get_source(source_id)

    @staticmethod
    def _decode_source(row) -> dict:
        item = dict(row)
        item["authors"] = _load(item.pop("authors_json", "[]"), [])
        item["metadata"] = _load(item.pop("metadata_json", "{}"), {})
        return item

    def get_source(self, source_id: str) -> dict | None:
        with self.db.read() as conn:
            row = conn.execute(
                """
                SELECT s.*,
                       (SELECT a.id FROM literature_source_assets sa
                        JOIN literature_assets a ON a.id=sa.asset_id
                        WHERE sa.source_id=s.id ORDER BY sa.created_at LIMIT 1) AS asset_id,
                       (SELECT a.relative_path FROM literature_source_assets sa
                        JOIN literature_assets a ON a.id=sa.asset_id
                        WHERE sa.source_id=s.id ORDER BY sa.created_at LIMIT 1) AS relative_path,
                       (SELECT a.sha256 FROM literature_source_assets sa
                        JOIN literature_assets a ON a.id=sa.asset_id
                        WHERE sa.source_id=s.id ORDER BY sa.created_at LIMIT 1) AS sha256,
                       (SELECT sa.extension FROM literature_source_assets sa
                        WHERE sa.source_id=s.id ORDER BY sa.created_at LIMIT 1) AS extension,
                       (SELECT a.size_bytes FROM literature_source_assets sa
                        JOIN literature_assets a ON a.id=sa.asset_id
                        WHERE sa.source_id=s.id ORDER BY sa.created_at LIMIT 1) AS size_bytes,
                       (SELECT pr.id FROM literature_parse_runs pr
                        WHERE pr.source_id=s.id AND pr.status='PARSED'
                        ORDER BY pr.started_at DESC LIMIT 1) AS latest_parse_run_id,
                       (SELECT pr.status FROM literature_parse_runs pr
                        WHERE pr.source_id=s.id
                        ORDER BY pr.started_at DESC LIMIT 1) AS latest_parse_status
                FROM literature_sources s WHERE s.id=? AND s.archived_at IS NULL
                """,
                (source_id,),
            ).fetchone()
            return self._decode_source(row) if row else None

    def list_sources(self, project_id: str | None, limit: int = 500) -> list[dict]:
        if not project_id:
            return []
        with self.db.read() as conn:
            rows = conn.execute(
                """
                SELECT s.*,
                       (SELECT a.id FROM literature_source_assets sa
                        JOIN literature_assets a ON a.id=sa.asset_id
                        WHERE sa.source_id=s.id ORDER BY sa.created_at LIMIT 1) AS asset_id,
                       (SELECT a.relative_path FROM literature_source_assets sa
                        JOIN literature_assets a ON a.id=sa.asset_id
                        WHERE sa.source_id=s.id ORDER BY sa.created_at LIMIT 1) AS relative_path,
                       (SELECT a.sha256 FROM literature_source_assets sa
                        JOIN literature_assets a ON a.id=sa.asset_id
                        WHERE sa.source_id=s.id ORDER BY sa.created_at LIMIT 1) AS sha256,
                       (SELECT sa.extension FROM literature_source_assets sa
                        WHERE sa.source_id=s.id ORDER BY sa.created_at LIMIT 1) AS extension,
                       (SELECT pr.status FROM literature_parse_runs pr
                        WHERE pr.source_id=s.id ORDER BY pr.started_at DESC LIMIT 1) AS latest_parse_status
                FROM literature_sources s
                WHERE s.project_id=? AND s.archived_at IS NULL
                ORDER BY s.updated_at DESC, s.title COLLATE NOCASE
                LIMIT ?
                """,
                (project_id, max(1, min(int(limit), 2000))),
            ).fetchall()
            return [self._decode_source(row) for row in rows]

    def get_asset_by_sha256(self, sha256: str) -> dict | None:
        with self.db.read() as conn:
            row = conn.execute(
                "SELECT * FROM literature_assets WHERE sha256=?", (sha256,)
            ).fetchone()
            return _dict(row)

    def archive_source(self, source_id: str) -> None:
        stamp = _now()
        with self.db.transaction() as conn:
            row = conn.execute(
                "SELECT project_id FROM literature_sources WHERE id=? AND archived_at IS NULL",
                (source_id,),
            ).fetchone()
            if row is None:
                raise KeyError(source_id)
            conn.execute(
                "UPDATE literature_sources SET status='ARCHIVED',archived_at=?,updated_at=? WHERE id=?",
                (stamp, stamp, source_id),
            )
            conn.execute(
                """
                INSERT INTO events(
                    id,project_id,event_type,entity_type,entity_id,payload_json,created_at
                ) VALUES(?,?,?,?,?,?,?)
                """,
                (_id(), row["project_id"], "LITERATURE_SOURCE_ARCHIVED",
                 "literature_source", source_id, "{}", stamp),
            )

    def create_parse_run(
        self, source_id: str, asset_id: str | None,
        parser_name: str, parser_version: str,
    ) -> str:
        run_id, stamp = _id(), _now()
        with self.db.transaction() as conn:
            source = conn.execute(
                "SELECT project_id FROM literature_sources WHERE id=? AND archived_at IS NULL",
                (source_id,),
            ).fetchone()
            if source is None:
                raise KeyError(source_id)
            conn.execute(
                """
                INSERT INTO literature_parse_runs(
                    id,source_id,asset_id,parser_name,parser_version,status,started_at
                ) VALUES(?,?,?,?,?,'PARSING',?)
                """,
                (run_id, source_id, asset_id, parser_name, parser_version, stamp),
            )
            conn.execute(
                """
                INSERT INTO events(
                    id,project_id,event_type,entity_type,entity_id,payload_json,created_at
                ) VALUES(?,?,?,?,?,?,?)
                """,
                (
                    _id(), source["project_id"], "LITERATURE_PARSE_STARTED",
                    "literature_parse_run", run_id,
                    _dump({"source_id": source_id, "parser": parser_name}),
                    stamp,
                ),
            )
        return run_id

    def complete_parse_run(
        self, run_id: str, *, metadata: dict,
        sections: list[dict], annotations: list[dict], references: list[dict],
    ) -> dict:
        stamp = _now()
        with self.db.transaction() as conn:
            run = conn.execute(
                """
                SELECT pr.*, s.project_id FROM literature_parse_runs pr
                JOIN literature_sources s ON s.id=pr.source_id WHERE pr.id=?
                """,
                (run_id,),
            ).fetchone()
            if run is None:
                raise KeyError(run_id)
            if run["status"] != "PARSING":
                raise ValueError("解析任务状态不是 PARSING，拒绝重复提交")
            for index, section in enumerate(sections):
                content = str(section.get("content", "")).strip()
                if not content:
                    continue
                conn.execute(
                    """
                    INSERT INTO literature_sections(
                        id,parse_run_id,section_index,heading,section_type,content,
                        page_start,page_end,locator_json,content_hash,created_at
                    ) VALUES(?,?,?,?,?,?,?,?,?,?,?)
                    """,
                    (
                        _id(), run_id, int(section.get("section_index", index)),
                        str(section.get("heading", "")),
                        str(section.get("section_type", "OTHER")),
                        content, section.get("page_start"), section.get("page_end"),
                        _dump(section.get("locator", {})),
                        section.get("content_hash") or __import__("hashlib").sha256(
                            content.encode("utf-8")
                        ).hexdigest(),
                        stamp,
                    ),
                )
            for annotation in annotations:
                confidence = max(0.0, min(1.0, float(annotation.get("anchor_confidence", 0.0))))
                conn.execute(
                    """
                    INSERT INTO literature_annotations(
                        id,parse_run_id,annotation_type,author,source_date,comment_text,
                        quoted_text,page_number,location_json,anchor_context,
                        anchor_confidence,raw_json,review_status,created_at
                    ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                    """,
                    (
                        _id(), run_id, annotation.get("annotation_type", "COMMENT"),
                        annotation.get("author", ""), annotation.get("source_date", ""),
                        annotation.get("comment_text", ""), annotation.get("quoted_text", ""),
                        annotation.get("page_number"), _dump(annotation.get("location", {})),
                        annotation.get("anchor_context", ""), confidence,
                        _dump(annotation.get("raw", {})),
                        annotation.get("review_status", "PENDING_REVIEW"), stamp,
                    ),
                )
            for index, reference in enumerate(references):
                conn.execute(
                    """
                    INSERT INTO literature_references(
                        id,parse_run_id,reference_index,raw_text,doi,title,
                        authors_json,publication_year,metadata_json,created_at
                    ) VALUES(?,?,?,?,?,?,?,?,?,?)
                    """,
                    (
                        _id(), run_id, int(reference.get("reference_index", index)),
                        reference.get("raw_text", ""), reference.get("doi", ""),
                        reference.get("title", ""), _dump(reference.get("authors", [])),
                        reference.get("publication_year"), _dump(reference.get("metadata", {})),
                        stamp,
                    ),
                )

            conn.execute(
                """
                UPDATE literature_parse_runs
                SET status='PARSED',metadata_json=?,finished_at=?,error_text=''
                WHERE id=?
                """,
                (_dump(metadata), stamp, run_id),
            )
            source_id = run["source_id"]
            old = conn.execute(
                "SELECT title,authors_json,publication,publication_year,doi,url,abstract,language,metadata_json "
                "FROM literature_sources WHERE id=?",
                (source_id,),
            ).fetchone()
            authors = _load(old["authors_json"], [])
            parsed_authors = metadata.get("authors") or []
            merged_authors = authors or parsed_authors
            old_metadata = _load(old["metadata_json"], {})
            merged_metadata = dict(old_metadata)
            merged_metadata.update(metadata)
            old_title_is_fallback = bool(old_metadata.get("title_is_fallback"))
            parsed_title_is_fallback = bool(metadata.get("title_is_fallback"))
            parsed_title = str(metadata.get("title") or "").strip()
            parsed_title_is_valid = bool(
                parsed_title
                and not parsed_title.isdigit()
                and parsed_title.casefold() not in {"untitled", "unknown", "none", "null"}
            )
            # Never replace a useful filename/user title with a numeric or
            # otherwise weak parser fallback. A trusted parser title may
            # replace the import-time filename fallback.
            if old_title_is_fallback or not old["title"]:
                final_title = (
                    parsed_title
                    if parsed_title_is_valid and not parsed_title_is_fallback
                    else old["title"]
                )
            else:
                final_title = old["title"]
            conn.execute(
                """
                UPDATE literature_sources SET
                    title=?, authors_json=?,
                    publication=CASE WHEN publication='' THEN ? ELSE publication END,
                    publication_year=COALESCE(publication_year,?),
                    doi=CASE WHEN doi='' THEN ? ELSE doi END,
                    url=CASE WHEN url='' THEN ? ELSE url END,
                    abstract=CASE WHEN abstract='' THEN ? ELSE abstract END,
                    language=CASE WHEN language='' THEN ? ELSE language END,
                    metadata_json=?,status='PARSED',updated_at=?
                WHERE id=?
                """,
                (
                    final_title, _dump(merged_authors),
                    metadata.get("publication") or old["publication"],
                    metadata.get("publication_year") or old["publication_year"],
                    metadata.get("doi") or old["doi"], metadata.get("url") or old["url"],
                    metadata.get("abstract") or old["abstract"],
                    metadata.get("language") or old["language"],
                    _dump(merged_metadata), stamp, source_id,
                ),
            )
            conn.execute(
                """
                INSERT INTO events(
                    id,project_id,event_type,entity_type,entity_id,payload_json,created_at
                ) VALUES(?,?,?,?,?,?,?)
                """,
                (
                    _id(), run["project_id"], "LITERATURE_PARSE_COMPLETED",
                    "literature_parse_run", run_id,
                    _dump({
                        "source_id": source_id, "sections": len(sections),
                        "annotations": len(annotations), "references": len(references),
                    }),
                    stamp,
                ),
            )
        return self.get_source(run["source_id"])

    def fail_parse_run(self, run_id: str, error_text: str) -> None:
        stamp = _now()
        with self.db.transaction() as conn:
            row = conn.execute(
                """
                SELECT pr.source_id,s.project_id FROM literature_parse_runs pr
                JOIN literature_sources s ON s.id=pr.source_id WHERE pr.id=?
                """,
                (run_id,),
            ).fetchone()
            if row is None:
                return
            conn.execute(
                "UPDATE literature_parse_runs SET status='FAILED',error_text=?,finished_at=? WHERE id=?",
                (str(error_text)[:4000], stamp, run_id),
            )
            conn.execute(
                "UPDATE literature_sources SET status='PARSE_FAILED',updated_at=? WHERE id=?",
                (stamp, row["source_id"]),
            )
            conn.execute(
                """
                INSERT INTO events(
                    id,project_id,event_type,entity_type,entity_id,payload_json,created_at
                ) VALUES(?,?,?,?,?,?,?)
                """,
                (
                    _id(), row["project_id"], "LITERATURE_PARSE_FAILED",
                    "literature_parse_run", run_id,
                    _dump({"source_id": row["source_id"], "error": str(error_text)[:1000]}),
                    stamp,
                ),
            )

    def latest_parse_run(self, source_id: str) -> dict | None:
        with self.db.read() as conn:
            row = conn.execute(
                """
                SELECT * FROM literature_parse_runs
                WHERE source_id=? AND status='PARSED'
                ORDER BY started_at DESC LIMIT 1
                """,
                (source_id,),
            ).fetchone()
            if not row:
                return None
            item = dict(row)
            item["metadata"] = _load(item.pop("metadata_json"), {})
            return item

    def list_sections(self, source_id: str, parse_run_id: str | None = None) -> list[dict]:
        if parse_run_id is None:
            run = self.latest_parse_run(source_id)
            if not run:
                return []
            parse_run_id = run["id"]
        with self.db.read() as conn:
            rows = conn.execute(
                "SELECT * FROM literature_sections WHERE parse_run_id=? ORDER BY section_index",
                (parse_run_id,),
            ).fetchall()
            result = []
            for row in rows:
                item = dict(row)
                item["locator"] = _load(item.pop("locator_json"), {})
                result.append(item)
            return result

    def list_annotations(self, source_id: str, parse_run_id: str | None = None) -> list[dict]:
        if parse_run_id is None:
            run = self.latest_parse_run(source_id)
            if not run:
                return []
            parse_run_id = run["id"]
        with self.db.read() as conn:
            rows = conn.execute(
                "SELECT * FROM literature_annotations WHERE parse_run_id=? ORDER BY page_number,id",
                (parse_run_id,),
            ).fetchall()
            result = []
            for row in rows:
                item = dict(row)
                item["location"] = _load(item.pop("location_json"), {})
                item["raw"] = _load(item.pop("raw_json"), {})
                result.append(item)
            return result

    def list_references(self, source_id: str, parse_run_id: str | None = None) -> list[dict]:
        if parse_run_id is None:
            run = self.latest_parse_run(source_id)
            if not run:
                return []
            parse_run_id = run["id"]
        with self.db.read() as conn:
            rows = conn.execute(
                "SELECT * FROM literature_references WHERE parse_run_id=? ORDER BY reference_index",
                (parse_run_id,),
            ).fetchall()
            return [
                {
                    **dict(row),
                    "authors": _load(row["authors_json"], []),
                    "metadata": _load(row["metadata_json"], {}),
                }
                for row in rows
            ]

    def create_knowledge_candidates(
        self, *, project_id: str, source_id: str, parse_run_id: str,
        candidates: list[dict], provider: str, model: str, prompt_version: str,
    ) -> list[dict]:
        stamp = _now()
        ids = []
        with self.db.transaction() as conn:
            source = conn.execute(
                "SELECT project_id FROM literature_sources WHERE id=?",
                (source_id,),
            ).fetchone()
            if source is None or source["project_id"] != project_id:
                raise ValueError("知识候选的项目与文献来源不匹配")
            run = conn.execute(
                "SELECT id FROM literature_parse_runs WHERE id=? AND source_id=? AND status='PARSED'",
                (parse_run_id, source_id),
            ).fetchone()
            if run is None:
                raise ValueError("知识提炼必须基于已完成的解析版本")
            for item in candidates:
                candidate_id = _id()
                conn.execute(
                    """
                    INSERT INTO knowledge_candidates(
                        id,project_id,source_id,parse_run_id,candidate_type,title,
                        statement,explanation,confidence,evidence_json,evidence_verified,
                        status,extraction_provider,extraction_model,prompt_version,created_at
                    ) VALUES(?,?,?,?,?,?,?,?,?,?,?,'PENDING_REVIEW',?,?,?,?)
                    """,
                    (
                        candidate_id, project_id, source_id, parse_run_id,
                        item.get("candidate_type", "RESEARCH_NOTE"),
                        item.get("title", "未命名知识候选"),
                        item.get("statement", ""), item.get("explanation", ""),
                        float(item.get("confidence", 0.0)),
                        _dump(item.get("evidence", [])),
                        1 if item.get("evidence_verified") else 0,
                        provider, model, prompt_version, stamp,
                    ),
                )
                ids.append(candidate_id)
            conn.execute(
                """
                INSERT INTO events(
                    id,project_id,event_type,entity_type,entity_id,payload_json,created_at
                ) VALUES(?,?,?,?,?,?,?)
                """,
                (
                    _id(), project_id, "KNOWLEDGE_CANDIDATES_EXTRACTED",
                    "literature_source", source_id,
                    _dump({"candidate_count": len(ids), "provider": provider, "model": model}),
                    stamp,
                ),
            )
        return [self.get_knowledge_candidate(candidate_id) for candidate_id in ids]

    def get_knowledge_candidate(self, candidate_id: str) -> dict | None:
        with self.db.read() as conn:
            row = conn.execute(
                "SELECT * FROM knowledge_candidates WHERE id=?", (candidate_id,)
            ).fetchone()
            if not row:
                return None
            item = dict(row)
            item["evidence"] = _load(item.pop("evidence_json"), [])
            item["evidence_verified"] = bool(item["evidence_verified"])
            return item

    def list_knowledge_candidates(
        self, project_id: str, status: str | None = None, limit: int = 500
    ) -> list[dict]:
        if not project_id:
            return []
        sql = "SELECT * FROM knowledge_candidates WHERE project_id=?"
        params: list[Any] = [project_id]
        if status:
            sql += " AND status=?"
            params.append(status)
        sql += " ORDER BY created_at DESC LIMIT ?"
        params.append(max(1, min(int(limit), 2000)))
        with self.db.read() as conn:
            rows = conn.execute(sql, params).fetchall()
            result = []
            for row in rows:
                item = dict(row)
                item["evidence"] = _load(item.pop("evidence_json"), [])
                item["evidence_verified"] = bool(item["evidence_verified"])
                result.append(item)
            return result

    def review_knowledge_candidate(
        self, candidate_id: str, *, decision: str,
        reviewed_by: str = "USER", note: str = "",
    ) -> dict:
        decision = decision.upper()
        if decision not in {"APPROVED", "REJECTED"}:
            raise ValueError("审核决定只能是 APPROVED 或 REJECTED")
        stamp = _now()
        with self.db.transaction() as conn:
            row = conn.execute(
                "SELECT * FROM knowledge_candidates WHERE id=?", (candidate_id,)
            ).fetchone()
            if row is None:
                raise KeyError(candidate_id)
            if row["status"] != "PENDING_REVIEW":
                raise ValueError("该候选已经审核，不允许重复覆盖审核结果")
            if decision == "APPROVED" and not row["evidence_verified"]:
                raise ValueError("证据片段未通过原文校验，不能批准入库")

            if decision == "APPROVED":
                evidence_items = _load(row["evidence_json"], [])
                if not evidence_items:
                    raise ValueError("知识候选没有原文证据，不能批准入库")
                knowledge_id = _id()
                conn.execute(
                    """
                    INSERT INTO knowledge_items(
                        id,project_id,knowledge_type,title,statement,explanation,
                        confidence,status,source_candidate_id,created_at,updated_at
                    ) VALUES(?,?,?,?,?,?,?,'CONFIRMED',?,?,?)
                    """,
                    (
                        knowledge_id, row["project_id"], row["candidate_type"],
                        row["title"], row["statement"], row["explanation"],
                        row["confidence"], candidate_id, stamp, stamp,
                    ),
                )
                for evidence in evidence_items:
                    if not evidence.get("verified") or not str(evidence.get("quote", "")).strip():
                        raise ValueError("存在未通过核验的证据片段，不能批准入库")
                    section = conn.execute(
                        """
                        SELECT id,content FROM literature_sections
                        WHERE parse_run_id=? AND section_index=?
                        """,
                        (row["parse_run_id"], int(evidence["section_index"])),
                    ).fetchone()
                    if section is None:
                        raise ValueError("知识证据引用了不存在的论文段落")
                    normalised_quote = " ".join(str(evidence["quote"]).split()).casefold()
                    normalised_content = " ".join(str(section["content"]).split()).casefold()
                    if normalised_quote not in normalised_content:
                        raise ValueError("知识证据与数据库中的原文不一致，拒绝批准")
                    conn.execute(
                        """
                        INSERT INTO knowledge_evidence(
                            knowledge_id,parse_run_id,section_id,relation_type,quote,created_at
                        ) VALUES(?,?,?,'SUPPORTS',?,?)
                        """,
                        (
                            knowledge_id, row["parse_run_id"], section["id"],
                            evidence["quote"], stamp,
                        ),
                    )

            conn.execute(
                """
                UPDATE knowledge_candidates SET status=?,reviewed_by=?,review_note=?,reviewed_at=?
                WHERE id=? AND status='PENDING_REVIEW'
                """,
                (decision, reviewed_by, note, stamp, candidate_id),
            )
            conn.execute(
                """
                INSERT INTO events(
                    id,project_id,event_type,entity_type,entity_id,payload_json,created_at
                ) VALUES(?,?,?,?,?,?,?)
                """,
                (
                    _id(), row["project_id"], "KNOWLEDGE_CANDIDATE_REVIEWED",
                    "knowledge_candidate", candidate_id,
                    _dump({"decision": decision, "reviewed_by": reviewed_by, "note": note}),
                    stamp,
                ),
            )
        return self.get_knowledge_candidate(candidate_id)

    def get_knowledge_item(self, knowledge_id: str) -> dict | None:
        with self.db.read() as conn:
            row = conn.execute(
                "SELECT * FROM knowledge_items WHERE id=? AND archived_at IS NULL",
                (knowledge_id,),
            ).fetchone()
            if not row:
                return None
            item = dict(row)
            evidence = conn.execute(
                """
                SELECT ke.*, ls.heading, ls.section_type, ls.page_start, ls.page_end
                FROM knowledge_evidence ke
                JOIN literature_sections ls ON ls.id=ke.section_id
                WHERE ke.knowledge_id=? ORDER BY ls.section_index
                """,
                (knowledge_id,),
            ).fetchall()
            item["evidence"] = [dict(x) for x in evidence]
            return item

    def list_knowledge_items(self, project_id: str) -> list[dict]:
        if not project_id:
            return []
        with self.db.read() as conn:
            rows = conn.execute(
                """
                SELECT ki.*, s.title AS source_title, s.doi AS source_doi
                FROM knowledge_items ki
                JOIN knowledge_candidates kc ON kc.id=ki.source_candidate_id
                JOIN literature_sources s ON s.id=kc.source_id
                WHERE ki.project_id=? AND ki.archived_at IS NULL
                ORDER BY ki.created_at DESC
                """,
                (project_id,),
            ).fetchall()
            return [dict(row) for row in rows]

    def upsert_code_repository(
        self, *, project_id: str, owner: str, repository_name: str,
        full_name: str, html_url: str, description: str, default_branch: str,
        stars: int, forks: int, license_name: str, topics: list[str],
        readme_text: str, tree: list[dict], metadata: dict,
    ) -> dict:
        source = self.create_source(
            project_id=project_id, source_kind="CODE_REPOSITORY",
            title=full_name, url=html_url, abstract=description,
            metadata=metadata,
        )
        stamp = _now()
        with self.db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO code_repositories(
                    source_id,owner,repository_name,full_name,html_url,description,
                    default_branch,stars,forks,license,topics_json,readme_text,
                    tree_json,sync_status,synced_at,last_error
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,'SYNCED',?,'')
                ON CONFLICT(source_id) DO UPDATE SET
                    owner=excluded.owner,repository_name=excluded.repository_name,
                    full_name=excluded.full_name,html_url=excluded.html_url,
                    description=excluded.description,default_branch=excluded.default_branch,
                    stars=excluded.stars,forks=excluded.forks,license=excluded.license,
                    topics_json=excluded.topics_json,readme_text=excluded.readme_text,
                    tree_json=excluded.tree_json,sync_status='SYNCED',
                    synced_at=excluded.synced_at,last_error=''
                """,
                (
                    source["id"], owner, repository_name, full_name, html_url,
                    description, default_branch, int(stars), int(forks),
                    license_name, _dump(topics), readme_text, _dump(tree), stamp,
                ),
            )
        return self.get_code_repository(source["id"])

    def get_code_repository(self, source_id: str) -> dict | None:
        with self.db.read() as conn:
            row = conn.execute(
                "SELECT * FROM code_repositories WHERE source_id=?", (source_id,)
            ).fetchone()
            if not row:
                return None
            item = dict(row)
            item["topics"] = _load(item.pop("topics_json"), [])
            item["tree"] = _load(item.pop("tree_json"), [])
            return item

    def list_code_repositories(self, project_id: str) -> list[dict]:
        with self.db.read() as conn:
            rows = conn.execute(
                """
                SELECT cr.* FROM code_repositories cr
                JOIN literature_sources s ON s.id=cr.source_id
                WHERE s.project_id=? AND s.archived_at IS NULL
                ORDER BY cr.synced_at DESC
                """,
                (project_id,),
            ).fetchall()
            result = []
            for row in rows:
                item = dict(row)
                item["topics"] = _load(item.pop("topics_json"), [])
                item["tree"] = _load(item.pop("tree_json"), [])
                result.append(item)
            return result
