"""Persistent manuscript storage for P7.

All SQL and transaction boundaries live here. Manuscript history is append-only:
section versions and full-manuscript snapshots are never overwritten.
"""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from datetime import datetime, timezone
from typing import Any


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _load(value: str | None, fallback):
    try:
        return json.loads(value) if value else fallback
    except (TypeError, json.JSONDecodeError):
        return fallback


def _sha256(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _slug(value: str) -> str:
    value = re.sub(r"[^\w]+", "_", (value or "").strip(), flags=re.UNICODE).strip("_")
    return value.lower()[:48] or "section"


class ConcurrentManuscriptUpdate(RuntimeError):
    """Raised when a section changed after the editor loaded it."""


class ManuscriptRepository:
    def __init__(self, database):
        self.db = database

    @staticmethod
    def _decode_manuscript(row) -> dict:
        item = dict(row)
        item["profile"] = _load(item.pop("profile_json", "{}"), {})
        return item

    @staticmethod
    def _decode_version(row) -> dict:
        item = dict(row)
        item["snapshot"] = _load(item.pop("snapshot_json", "{}"), {})
        return item

    def create_manuscript(
        self,
        *,
        project_id: str,
        title: str,
        document_type: str,
        target_venue: str = "",
        language: str = "English",
        citation_style: str = "numeric",
        profile: dict | None = None,
        sections: list[dict],
        legacy_migration_key: str | None = None,
        allow_archived_project: bool = False,
    ) -> dict:
        manuscript_id = str(uuid.uuid4())
        stamp = _now()
        title = (title or "").strip()
        if not title:
            raise ValueError("稿件标题不能为空")
        if not sections:
            raise ValueError("稿件至少需要一个章节")
        with self.db.transaction() as conn:
            project_sql = (
                "SELECT id FROM projects WHERE id=?"
                if allow_archived_project
                else "SELECT id FROM projects WHERE id=? AND status='ACTIVE' AND archived_at IS NULL"
            )
            project = conn.execute(project_sql, (project_id,)).fetchone()
            if project is None:
                raise KeyError(f"活动科研项目不存在：{project_id}")
            conn.execute(
                """
                INSERT INTO manuscripts(
                    id,project_id,title,document_type,target_venue,language,
                    citation_style,profile_json,status,current_version_no,
                    legacy_migration_key,created_at,updated_at
                ) VALUES(?,?,?,?,?,?,?,?, 'DRAFT',0,?,?,?)
                """,
                (
                    manuscript_id, project_id, title, document_type,
                    (target_venue or "").strip(), (language or "English").strip(),
                    (citation_style or "numeric").strip().lower(),
                    _json(profile or {}), legacy_migration_key, stamp, stamp,
                ),
            )
            for position, section in enumerate(sections):
                key = _slug(section.get("key") or section.get("title") or f"section_{position+1}")
                section_title = (section.get("title") or key).strip()
                conn.execute(
                    """
                    INSERT INTO manuscript_sections(
                        id,manuscript_id,section_key,title,position,content,
                        current_version_no,updated_at
                    ) VALUES(?,?,?,?,?,'',0,?)
                    """,
                    (str(uuid.uuid4()), manuscript_id, key, section_title, position, stamp),
                )
        return self.get_manuscript(manuscript_id)

    def list_manuscripts(self, project_id: str, limit: int = 200) -> list[dict]:
        if not project_id:
            return []
        with self.db.read() as conn:
            rows = conn.execute(
                """
                SELECT * FROM manuscripts
                WHERE project_id=? AND archived_at IS NULL
                ORDER BY updated_at DESC,id DESC LIMIT ?
                """,
                (project_id, max(1, min(int(limit), 1000))),
            ).fetchall()
        return [self._decode_manuscript(row) for row in rows]

    def get_manuscript(self, manuscript_id: str) -> dict | None:
        with self.db.read() as conn:
            row = conn.execute(
                "SELECT * FROM manuscripts WHERE id=? AND archived_at IS NULL",
                (manuscript_id,),
            ).fetchone()
            if row is None:
                return None
            item = self._decode_manuscript(row)
            section_rows = conn.execute(
                """
                SELECT * FROM manuscript_sections
                WHERE manuscript_id=? ORDER BY position,id
                """,
                (manuscript_id,),
            ).fetchall()
            item["sections"] = [dict(section) for section in section_rows]
            return item

    def update_manuscript(self, manuscript_id: str, **fields) -> dict:
        allowed = {
            "title", "target_venue", "language", "citation_style",
            "profile", "status",
        }
        unknown = set(fields) - allowed
        if unknown:
            raise ValueError(f"不允许更新的稿件字段：{sorted(unknown)}")
        if not fields:
            result = self.get_manuscript(manuscript_id)
            if result is None:
                raise KeyError(manuscript_id)
            return result
        updates = []
        params = []
        for key, value in fields.items():
            if key == "profile":
                column, value = "profile_json", _json(value or {})
            else:
                column = key
                if isinstance(value, str):
                    value = value.strip()
            updates.append(f"{column}=?")
            params.append(value)
        updates.append("updated_at=?")
        params.extend([_now(), manuscript_id])
        with self.db.transaction() as conn:
            cursor = conn.execute(
                f"UPDATE manuscripts SET {','.join(updates)} "
                "WHERE id=? AND archived_at IS NULL",
                params,
            )
            if cursor.rowcount != 1:
                raise KeyError(manuscript_id)
        return self.get_manuscript(manuscript_id)

    def ensure_section(
        self, manuscript_id: str, section_key: str, title: str, position: int | None = None
    ) -> dict:
        key = _slug(section_key or title)
        stamp = _now()
        with self.db.transaction() as conn:
            manuscript = conn.execute(
                "SELECT id FROM manuscripts WHERE id=? AND archived_at IS NULL",
                (manuscript_id,),
            ).fetchone()
            if manuscript is None:
                raise KeyError(manuscript_id)
            row = conn.execute(
                "SELECT * FROM manuscript_sections WHERE manuscript_id=? AND section_key=?",
                (manuscript_id, key),
            ).fetchone()
            if row is None:
                if position is None:
                    position = conn.execute(
                        "SELECT COALESCE(MAX(position),-1)+1 FROM manuscript_sections WHERE manuscript_id=?",
                        (manuscript_id,),
                    ).fetchone()[0]
                section_id = str(uuid.uuid4())
                conn.execute(
                    """
                    INSERT INTO manuscript_sections(
                        id,manuscript_id,section_key,title,position,content,
                        current_version_no,updated_at
                    ) VALUES(?,?,?,?,?,'',0,?)
                    """,
                    (section_id, manuscript_id, key, (title or key).strip(), int(position), stamp),
                )
                row = conn.execute(
                    "SELECT * FROM manuscript_sections WHERE id=?", (section_id,)
                ).fetchone()
        return dict(row)

    def list_section_versions(self, manuscript_id: str, section_id: str) -> list[dict]:
        with self.db.read() as conn:
            rows = conn.execute(
                """
                SELECT v.* FROM manuscript_section_versions v
                JOIN manuscript_sections s ON s.id=v.section_id
                WHERE v.manuscript_id=? AND v.section_id=?
                ORDER BY v.version_no DESC
                """,
                (manuscript_id, section_id),
            ).fetchall()
        return [dict(row) for row in rows]

    def list_manuscript_versions(self, manuscript_id: str) -> list[dict]:
        with self.db.read() as conn:
            rows = conn.execute(
                """
                SELECT * FROM manuscript_versions
                WHERE manuscript_id=? ORDER BY version_no DESC
                """,
                (manuscript_id,),
            ).fetchall()
        return [self._decode_version(row) for row in rows]

    def add_reference(
        self, manuscript_id: str, source_id: str, citation_key: str
    ) -> dict:
        citation_key = (citation_key or "").strip()
        if not citation_key:
            raise ValueError("citation_key 不能为空")
        reference_id = str(uuid.uuid4())
        stamp = _now()
        with self.db.transaction() as conn:
            manuscript = conn.execute(
                "SELECT project_id FROM manuscripts WHERE id=? AND archived_at IS NULL",
                (manuscript_id,),
            ).fetchone()
            source = conn.execute(
                "SELECT project_id FROM literature_sources WHERE id=? AND archived_at IS NULL",
                (source_id,),
            ).fetchone()
            if manuscript is None:
                raise KeyError(manuscript_id)
            if source is None:
                raise KeyError(source_id)
            if manuscript["project_id"] != source["project_id"]:
                raise ValueError("只能引用当前科研项目中的文献来源")
            existing = conn.execute(
                "SELECT * FROM manuscript_references WHERE manuscript_id=? AND source_id=?",
                (manuscript_id, source_id),
            ).fetchone()
            if existing:
                return dict(existing)
            collision = conn.execute(
                "SELECT id FROM manuscript_references WHERE manuscript_id=? AND citation_key=?",
                (manuscript_id, citation_key),
            ).fetchone()
            if collision:
                suffix = 2
                base = citation_key
                while conn.execute(
                    "SELECT 1 FROM manuscript_references WHERE manuscript_id=? AND citation_key=?",
                    (manuscript_id, f"{base}_{suffix}"),
                ).fetchone():
                    suffix += 1
                citation_key = f"{base}_{suffix}"
            conn.execute(
                """
                INSERT INTO manuscript_references(
                    id,manuscript_id,citation_key,source_id,status,created_at
                ) VALUES(?,?,?,?,'ACTIVE',?)
                """,
                (reference_id, manuscript_id, citation_key, source_id, stamp),
            )
            conn.execute(
                "UPDATE manuscripts SET updated_at=? WHERE id=?",
                (stamp, manuscript_id),
            )
            row = conn.execute(
                "SELECT * FROM manuscript_references WHERE id=?", (reference_id,)
            ).fetchone()
        return dict(row)

    def list_references(self, manuscript_id: str) -> list[dict]:
        with self.db.read() as conn:
            rows = conn.execute(
                """
                SELECT r.id AS reference_id,r.manuscript_id,r.citation_key,r.source_id,
                       r.status,r.created_at,s.title,s.authors_json,s.publication,
                       s.publication_year,s.doi,s.url,s.abstract
                FROM manuscript_references r
                JOIN literature_sources s ON s.id=r.source_id
                WHERE r.manuscript_id=? AND r.status='ACTIVE'
                  AND s.archived_at IS NULL
                ORDER BY r.created_at,r.citation_key
                """,
                (manuscript_id,),
            ).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["authors"] = _load(item.pop("authors_json", "[]"), [])
            result.append(item)
        return result

    def list_evidence_links(
        self, manuscript_id: str, section_id: str | None = None
    ) -> list[dict]:
        sql = """
            SELECT e.*,r.citation_key,r.source_id,s.title AS source_title,
                   s.doi,s.publication,s.publication_year
            FROM manuscript_evidence_links e
            JOIN manuscript_sections ms ON ms.id=e.section_id
            JOIN manuscript_references r ON r.id=e.reference_id
            JOIN literature_sources s ON s.id=r.source_id
            WHERE ms.manuscript_id=?
        """
        params: list[Any] = [manuscript_id]
        if section_id:
            sql += " AND e.section_id=?"
            params.append(section_id)
        sql += " ORDER BY e.created_at,e.id"
        with self.db.read() as conn:
            rows = conn.execute(sql, params).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["locator"] = _load(item.pop("locator_json", "{}"), {})
            result.append(item)
        return result

    def validate_evidence_items(self, project_id: str, evidence_items: list[dict]) -> None:
        """Validate that each evidence chunk is still the active P4 index result."""
        with self.db.read() as conn:
            for item in evidence_items:
                row = conn.execute(
                    """
                    SELECT c.id,c.source_id,c.project_id,c.parse_run_id,c.section_id,
                           c.index_run_id,pr.status AS parse_status,
                           s.project_id AS source_project_id,
                           (SELECT pr2.id FROM literature_parse_runs pr2
                            WHERE pr2.source_id=c.source_id AND pr2.status='PARSED'
                            ORDER BY pr2.started_at DESC,pr2.id DESC LIMIT 1) AS latest_parse_run,
                           (SELECT ir2.id FROM retrieval_index_runs ir2
                            WHERE ir2.source_id=c.source_id
                              AND ir2.parse_run_id=c.parse_run_id
                              AND ir2.status='COMPLETED'
                            ORDER BY ir2.created_at DESC,ir2.id DESC LIMIT 1) AS latest_index_run
                    FROM literature_chunks c
                    JOIN literature_parse_runs pr ON pr.id=c.parse_run_id
                    JOIN literature_sources s ON s.id=c.source_id
                    WHERE c.id=?
                    """,
                    (item.get("chunk_id"),),
                ).fetchone()
                if row is None:
                    raise ValueError("检索证据分块已不存在，不能保存引用")
                if (
                    row["project_id"] != project_id
                    or row["source_project_id"] != project_id
                    or row["source_id"] != item.get("source_id")
                    or row["parse_run_id"] != item.get("parse_run_id")
                    or row["parse_status"] != "PARSED"
                    or row["latest_parse_run"] != item.get("parse_run_id")
                    or row["latest_index_run"] != row["index_run_id"]
                ):
                    raise ValueError("证据来源、项目、解析版本或索引版本不匹配；请重新检索")
                literature_section_id = item.get("literature_section_id")
                if literature_section_id and row["section_id"] != literature_section_id:
                    raise ValueError("证据章节定位与原始文献分块不一致")

    def _snapshot_payload(self, conn, manuscript_id: str) -> dict:
        manuscript_row = conn.execute(
            "SELECT * FROM manuscripts WHERE id=?", (manuscript_id,)
        ).fetchone()
        manuscript = self._decode_manuscript(manuscript_row)
        sections = [
            dict(row) for row in conn.execute(
                """
                SELECT section_key,title,position,content,current_version_no
                FROM manuscript_sections WHERE manuscript_id=?
                ORDER BY position,id
                """,
                (manuscript_id,),
            ).fetchall()
        ]
        references = [
            dict(row) for row in conn.execute(
                """
                SELECT r.citation_key,r.source_id,s.title,s.doi,s.publication,
                       s.publication_year,s.authors_json
                FROM manuscript_references r
                JOIN literature_sources s ON s.id=r.source_id
                WHERE r.manuscript_id=? AND r.status='ACTIVE'
                ORDER BY r.created_at,r.id
                """,
                (manuscript_id,),
            ).fetchall()
        ]
        for item in references:
            item["authors"] = _load(item.pop("authors_json", "[]"), [])
        evidence = [
            dict(row) for row in conn.execute(
                """
                SELECT e.reference_id,e.section_id,e.chunk_id,e.parse_run_id,
                       e.heading,e.quote,e.page_start,e.page_end,e.locator_json
                FROM manuscript_evidence_links e
                JOIN manuscript_sections ms ON ms.id=e.section_id
                WHERE ms.manuscript_id=?
                ORDER BY e.created_at,e.id
                """,
                (manuscript_id,),
            ).fetchall()
        ]
        for item in evidence:
            item["locator"] = _load(item.pop("locator_json", "{}"), {})
        return {
            "manuscript": {
                "id": manuscript["id"],
                "project_id": manuscript["project_id"],
                "title": manuscript["title"],
                "document_type": manuscript["document_type"],
                "target_venue": manuscript["target_venue"],
                "language": manuscript["language"],
                "citation_style": manuscript["citation_style"],
                "profile": manuscript["profile"],
            },
            "sections": sections,
            "references": references,
            "evidence_links": evidence,
        }

    def save_section_version(
        self,
        *,
        manuscript_id: str,
        section_key: str,
        content: str,
        expected_version: int,
        source_type: str = "HUMAN",
        change_reason: str = "",
        evidence_items: list[dict] | None = None,
    ) -> dict:
        content = str(content or "")
        if not content.strip():
            raise ValueError("章节正文不能为空")
        stamp = _now()
        section_version_id = str(uuid.uuid4())
        manuscript_version_id = str(uuid.uuid4())
        evidence_items = evidence_items or []
        with self.db.transaction() as conn:
            manuscript = conn.execute(
                "SELECT * FROM manuscripts WHERE id=? AND archived_at IS NULL",
                (manuscript_id,),
            ).fetchone()
            if manuscript is None:
                raise KeyError(manuscript_id)
            section = conn.execute(
                """
                SELECT * FROM manuscript_sections
                WHERE manuscript_id=? AND section_key=?
                """,
                (manuscript_id, _slug(section_key)),
            ).fetchone()
            if section is None:
                raise KeyError(f"章节不存在：{section_key}")
            current_version = int(section["current_version_no"])
            if int(expected_version) != current_version:
                raise ConcurrentManuscriptUpdate(
                    f"章节已被其他操作更新：当前 V{current_version}，"
                    f"编辑器基于 V{expected_version}。请刷新后再保存。"
                )
            manuscript_section_id = section["id"]

            # Resolve evidence IDs to stable citation keys. Only citations that
            # are explicitly present in the saved text become provenance links.
            citation_map: dict[str, str] = {}
            evidence_by_id = {}
            for evidence in evidence_items:
                citation_id = str(evidence.get("citation_id", "")).strip()
                source_id = str(evidence.get("source_id", "")).strip()
                if not citation_id or not source_id:
                    continue
                source = conn.execute(
                    "SELECT project_id FROM literature_sources "
                    "WHERE id=? AND archived_at IS NULL",
                    (source_id,),
                ).fetchone()
                if source is None or source["project_id"] != manuscript["project_id"]:
                    raise ValueError("证据来源不属于当前科研项目")
                existing_ref = conn.execute(
                    "SELECT id,citation_key FROM manuscript_references "
                    "WHERE manuscript_id=? AND source_id=?",
                    (manuscript_id, source_id),
                ).fetchone()
                if existing_ref:
                    reference_id = existing_ref["id"]
                    citation_key = existing_ref["citation_key"]
                else:
                    base_key = str(evidence.get("citation_key") or "ref_" + source_id[:8])
                    citation_key = base_key
                    suffix = 2
                    while conn.execute(
                        "SELECT 1 FROM manuscript_references "
                        "WHERE manuscript_id=? AND citation_key=?",
                        (manuscript_id, citation_key),
                    ).fetchone():
                        citation_key = f"{base_key}_{suffix}"
                        suffix += 1
                    reference_id = str(uuid.uuid4())
                    conn.execute(
                        """
                        INSERT INTO manuscript_references(
                            id,manuscript_id,citation_key,source_id,status,created_at
                        ) VALUES(?,?,?,?,'ACTIVE',?)
                        """,
                        (reference_id, manuscript_id, citation_key, source_id, stamp),
                    )
                citation_map[citation_id] = citation_key
                evidence_by_id[citation_id] = (evidence, reference_id)

            def replace_marker(match):
                citation_id = match.group(1)
                key = citation_map.get(citation_id)
                return f"[@{key}]" if key else "[UNVERIFIED_CITATION]"

            saved_content = re.sub(r"\[(S\d+)\]", replace_marker, content)
            used_ids = set(re.findall(r"\[(S\d+)\]", content))
            linked_count = 0
            for citation_id in used_ids:
                pair = evidence_by_id.get(citation_id)
                if not pair:
                    continue
                evidence, reference_id = pair
                chunk_id = str(evidence.get("chunk_id", "")).strip()
                parse_run_id = str(evidence.get("parse_run_id", "")).strip()
                if not chunk_id or not parse_run_id:
                    continue
                chunk = conn.execute(
                    """
                    SELECT c.id,c.source_id,c.project_id,c.parse_run_id,
                           c.heading,c.page_start,c.page_end,c.locator_json
                    FROM literature_chunks c
                    JOIN literature_parse_runs pr ON pr.id=c.parse_run_id
                    WHERE c.id=? AND c.source_id=? AND c.project_id=?
                      AND c.parse_run_id=? AND pr.status='PARSED'
                    """,
                    (
                        chunk_id, evidence["source_id"], manuscript["project_id"],
                        parse_run_id,
                    ),
                ).fetchone()
                if chunk is None:
                    raise ValueError("证据分块与文献解析版本不匹配或已失效")
                cursor = conn.execute(
                    """
                    INSERT OR IGNORE INTO manuscript_evidence_links(
                        id,reference_id,section_id,chunk_id,parse_run_id,
                        heading,quote,page_start,page_end,locator_json,created_at
                    ) VALUES(?,?,?,?,?,?,?,?,?,?,?)
                    """,
                    (
                        str(uuid.uuid4()), reference_id, manuscript_section_id,
                        chunk_id, parse_run_id,
                        str(evidence.get("heading") or chunk["heading"] or ""),
                        str(evidence.get("quote") or ""),
                        evidence.get("page_start", chunk["page_start"]),
                        evidence.get("page_end", chunk["page_end"]),
                        _json(evidence.get("locator") or _load(chunk["locator_json"], {})),
                        stamp,
                    ),
                )
                linked_count += max(0, cursor.rowcount)

            next_section_version = current_version + 1
            conn.execute(
                """
                INSERT INTO manuscript_section_versions(
                    id,manuscript_id,section_id,version_no,content,
                    content_sha256,source_type,change_reason,created_at
                ) VALUES(?,?,?,?,?,?,?,?,?)
                """,
                (
                    section_version_id, manuscript_id, manuscript_section_id,
                    next_section_version, saved_content, _sha256(saved_content),
                    source_type, change_reason, stamp,
                ),
            )
            conn.execute(
                """
                UPDATE manuscript_sections
                SET content=?,current_version_no=?,updated_at=?
                WHERE id=?
                """,
                (saved_content, next_section_version, stamp, manuscript_section_id),
            )

            manuscript_version_no = int(manuscript["current_version_no"]) + 1
            conn.execute(
                "UPDATE manuscripts SET current_version_no=?,updated_at=? WHERE id=?",
                (manuscript_version_no, stamp, manuscript_id),
            )
            snapshot = self._snapshot_payload(conn, manuscript_id)
            snapshot_json = _json(snapshot)
            conn.execute(
                """
                INSERT INTO manuscript_versions(
                    id,manuscript_id,version_no,snapshot_json,snapshot_sha256,
                    change_summary,created_at
                ) VALUES(?,?,?,?,?,?,?)
                """,
                (
                    manuscript_version_id, manuscript_id, manuscript_version_no,
                    snapshot_json, _sha256(snapshot_json),
                    (change_reason or f"更新章节：{section['title']}")[:1000], stamp,
                ),
            )
        return {
            "section_version_id": section_version_id,
            "section_id": manuscript_section_id,
            "section_version_no": next_section_version,
            "manuscript_version_id": manuscript_version_id,
            "manuscript_version_no": manuscript_version_no,
            "content": saved_content,
            "citation_map": citation_map,
            "linked_evidence_count": linked_count,
            "created_at": stamp,
        }

    def archive_manuscript(self, manuscript_id: str) -> None:
        with self.db.transaction() as conn:
            cursor = conn.execute(
                """
                UPDATE manuscripts SET status='ARCHIVED',archived_at=?,updated_at=?
                WHERE id=? AND archived_at IS NULL
                """,
                (_now(), _now(), manuscript_id),
            )
            if cursor.rowcount != 1:
                raise KeyError(manuscript_id)

    def migrate_legacy_artifacts(self) -> int:
        """Import old P2 manuscript_version artifacts without deleting them."""
        migrated = 0
        with self.db.read() as conn:
            rows = conn.execute(
                """
                SELECT * FROM artifacts
                WHERE artifact_type='manuscript_version'
                  AND project_id IS NOT NULL
                  AND archived_at IS NULL
                ORDER BY project_id,title,version_no,created_at,id
                """
            ).fetchall()
        grouped: dict[str, list[dict]] = {}
        for row in rows:
            grouped.setdefault(row["project_id"], []).append(dict(row))
        for project_id, artifacts in grouped.items():
            legacy_key = f"legacy_artifacts:{project_id}"
            with self.db.read() as conn:
                existing = conn.execute(
                    "SELECT id FROM manuscripts WHERE legacy_migration_key=?",
                    (legacy_key,),
                ).fetchone()
            if existing:
                manuscript_id = existing["id"]
            else:
                manuscript = self.create_manuscript(
                    project_id=project_id,
                    title="Legacy manuscript (migrated)",
                    document_type="JOURNAL_ARTICLE",
                    sections=[
                        {"key": "title", "title": "Title"},
                        {"key": "abstract", "title": "Abstract"},
                        {"key": "introduction", "title": "Introduction"},
                        {"key": "related_work", "title": "Related Work"},
                        {"key": "methods", "title": "Methods"},
                        {"key": "experiments", "title": "Experiments"},
                        {"key": "results", "title": "Results"},
                        {"key": "discussion", "title": "Discussion"},
                        {"key": "conclusion", "title": "Conclusion"},
                        {"key": "declarations", "title": "Declarations"},
                    ],
                    legacy_migration_key=legacy_key,
                    allow_archived_project=True,
                )
                manuscript_id = manuscript["id"]
            migrated_for_project = 0
            for artifact in artifacts:
                payload = _load(artifact.get("payload_json"), {})
                legacy_id = artifact["id"]
                chapter = str(payload.get("chapter") or artifact["title"] or "Introduction")
                key = _slug(chapter)
                content = str(payload.get("content") or "")
                if not content.strip():
                    continue
                with self.db.read() as conn:
                    already = conn.execute(
                        "SELECT 1 FROM manuscript_section_versions WHERE legacy_artifact_id=?",
                        (legacy_id,),
                    ).fetchone()
                if already:
                    continue
                section = self.ensure_section(manuscript_id, key, chapter)
                with self.db.transaction() as conn:
                    current = conn.execute(
                        "SELECT current_version_no FROM manuscript_sections WHERE id=?",
                        (section["id"],),
                    ).fetchone()[0]
                    version_no = max(int(artifact["version_no"]), int(current) + 1)
                    stamp = artifact.get("created_at") or _now()
                    conn.execute(
                        """
                        INSERT INTO manuscript_section_versions(
                            id,manuscript_id,section_id,version_no,content,
                            content_sha256,source_type,change_reason,
                            legacy_artifact_id,created_at
                        ) VALUES(?,?,?,?,?,?,?,?,?,?)
                        """,
                        (
                            str(uuid.uuid4()), manuscript_id, section["id"], version_no,
                            content, _sha256(content), "LEGACY",
                            "从 P2 manuscript_version artifact 迁移",
                            legacy_id, stamp,
                        ),
                    )
                    if version_no >= current:
                        conn.execute(
                            """
                            UPDATE manuscript_sections
                            SET content=?,current_version_no=?,updated_at=?
                            WHERE id=?
                            """,
                            (content, version_no, stamp, section["id"]),
                        )
                    conn.execute(
                        "UPDATE manuscripts SET updated_at=? WHERE id=?",
                        (stamp, manuscript_id),
                    )
                migrated += 1
                migrated_for_project += 1
            # A repeat startup with no new legacy artifact must not create a new snapshot.
            if migrated_for_project == 0:
                continue
            # Preserve a full-document snapshot after each project's legacy import.
            with self.db.transaction() as conn:
                manuscript_row = conn.execute(
                    "SELECT current_version_no FROM manuscripts WHERE id=?",
                    (manuscript_id,),
                ).fetchone()
                version_no = int(manuscript_row["current_version_no"]) + 1
                stamp = _now()
                snapshot = self._snapshot_payload(conn, manuscript_id)
                snapshot_json = _json(snapshot)
                conn.execute(
                    """
                    INSERT INTO manuscript_versions(
                        id,manuscript_id,version_no,snapshot_json,snapshot_sha256,
                        change_summary,created_at
                    ) VALUES(?,?,?,?,?,?,?)
                    """,
                    (
                        str(uuid.uuid4()), manuscript_id, version_no,
                        snapshot_json, _sha256(snapshot_json),
                        "P2 旧版稿件数据迁移", stamp,
                    ),
                )
                conn.execute(
                    "UPDATE manuscripts SET current_version_no=?,updated_at=? WHERE id=?",
                    (version_no, stamp, manuscript_id),
                )
        return migrated
