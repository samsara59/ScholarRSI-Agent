"""Automatic P3 annotation intake for ScholarRSI.

Imported mentor annotations remain machine-extracted evidence, not human labels.
They can drive prompt evaluation as weak supervision, while provenance and
confidence are retained. Low-quality records are quarantined automatically.
"""
from __future__ import annotations
import json, uuid
from datetime import datetime, timezone


def _now():
    return datetime.now(timezone.utc).isoformat()


class AnnotationIntakeService:
    MIN_QUOTE_CHARS = 8
    MIN_COMMENT_CHARS = 4

    def __init__(self, database, *, auto_sync=True):
        self.db = database
        self.last_sync = {"scanned": 0, "inserted": 0, "already_queued": 0, "quarantined": 0}
        self._ensure_quality_column()
        if auto_sync:
            try:
                self.last_sync = self.sync_p3_annotations()
            except Exception as exc:
                # Startup must not be blocked by one malformed source document.
                self.last_sync = {**self.last_sync, "error": f"{type(exc).__name__}: {exc}"}

    def _ensure_quality_column(self):
        """Add an additive quality field without rebuilding the installed v9 queue."""
        with self.db.transaction() as conn:
            columns={row[1] for row in conn.execute("PRAGMA table_info(annotation_intake_queue)").fetchall()}
            if "quality_status" not in columns:
                conn.execute("ALTER TABLE annotation_intake_queue ADD COLUMN quality_status TEXT NOT NULL DEFAULT 'NEEDS_REPAIR'")
            conn.execute("""UPDATE annotation_intake_queue
                SET quality_status=CASE
                    WHEN length(trim(COALESCE(quoted_text,'')))>=8
                     AND length(trim(COALESCE(comment_text,'')))>=4
                     AND COALESCE(anchor_confidence,0)>=0.50
                    THEN 'AUTO_READY' ELSE 'NEEDS_REPAIR' END
                WHERE quality_status='NEEDS_REPAIR'""")

    def sync_p3_annotations(self, project_id: str | None = None) -> dict:
        """Automatically ingest parsed P3 annotations; repeated runs are idempotent."""
        inserted = quarantined = 0
        with self.db.transaction() as conn:
            sql = """
                SELECT a.id AS annotation_id, a.parse_run_id, a.annotation_type,
                       a.author, a.source_date, a.comment_text, a.quoted_text,
                       a.page_number, a.location_json, a.anchor_context,
                       a.anchor_confidence, a.raw_json, pr.source_id,
                       s.project_id, s.title, s.source_kind,
                       CASE WHEN trim(COALESCE(s.title,''))='' OR trim(s.title) GLOB '[0-9]*'
                            THEN COALESCE(la.original_name,s.title,'') ELSE s.title END AS source_label,
                       la.sha256 AS source_sha256, la.original_name, la.relative_path
                FROM literature_annotations a
                JOIN literature_parse_runs pr ON pr.id=a.parse_run_id
                JOIN literature_sources s ON s.id=pr.source_id
                LEFT JOIN literature_source_assets lsa
                    ON lsa.source_id=s.id AND lsa.asset_role='ORIGINAL'
                LEFT JOIN literature_assets la ON la.id=lsa.asset_id
                WHERE trim(COALESCE(a.comment_text,'')) <> ''
            """
            params=[]
            if project_id:
                sql += " AND s.project_id=?"; params.append(project_id)
            rows=conn.execute(sql+" ORDER BY a.created_at,a.id", params).fetchall()
            for row in rows:
                r=dict(row)
                quote=str(r.get('quoted_text') or '').strip()
                comment=str(r.get('comment_text') or '').strip()
                context=str(r.get('anchor_context') or '').strip()
                confidence=float(r.get('anchor_confidence') or 0)
                # High confidence + usable quote/comment is auto-eligible. Other
                # records remain visible as quarantined evidence; neither is human-confirmed.
                eligible=(len(quote)>=self.MIN_QUOTE_CHARS and
                          len(comment)>=self.MIN_COMMENT_CHARS and confidence>=0.50)
                status='AUTO_READY' if eligible else 'NEEDS_REPAIR'
                cur=conn.execute("""
                    INSERT OR IGNORE INTO annotation_intake_queue(
                        id,project_id,source_id,parse_run_id,p3_annotation_id,
                        source_title,source_file_name,source_sha256,source_asset_relative_path,annotation_type,
                        author,source_date,comment_text,quoted_text,page_number,
                        location_json,anchor_context,anchor_confidence,raw_json,
                        status,created_at,updated_at,quality_status
                    ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,(
                    str(uuid.uuid4()),r['project_id'],r['source_id'],r['parse_run_id'],
                    r['annotation_id'],r['source_label'] or r['original_name'] or '未命名来源',
                    r['original_name'] or '',r['source_sha256'] or '',r['relative_path'] or '',r['annotation_type'],
                    r['author'],r['source_date'],comment,quote,r['page_number'],
                    r['location_json'] or '{}',context,confidence,r['raw_json'] or '{}','PENDING',_now(),_now(),status))
                inserted += cur.rowcount
                quarantined += int(cur.rowcount > 0 and not eligible)
        return {'scanned':len(rows),'inserted':inserted,'already_queued':len(rows)-inserted,'quarantined':quarantined}

    def list_queue(self, project_id: str | None = None, status: str | None = None, limit: int = 500):
        sql="SELECT * FROM annotation_intake_queue WHERE 1=1"; args=[]
        if project_id: sql += " AND project_id=?"; args.append(project_id)
        if status: sql += " AND status=?"; args.append(status.upper())
        sql += " ORDER BY created_at DESC,id LIMIT ?"; args.append(max(1,min(int(limit),2000)))
        with self.db.read() as conn:
            return [dict(x) for x in conn.execute(sql,args).fetchall()]

    def counts(self, project_id: str | None = None):
        sql="SELECT quality_status AS status,COUNT(*) AS n FROM annotation_intake_queue"; args=[]
        if project_id: sql += " WHERE project_id=?"; args.append(project_id)
        sql += " GROUP BY quality_status"
        with self.db.read() as conn:
            return {r['status']:r['n'] for r in conn.execute(sql,args).fetchall()}

    def list_auto_rsi_cases(
        self, project_id: str | None, limit: int = 5000, *,
        include_all_projects: bool = False,
    ):
        """PAPER_FAMILY_ID_V3_1: return P3 weak cases with paper-family grouping, without changing P3 rows."""
        if not project_id and not include_all_projects:
            return []
        with self.db.read() as conn:
            tables = {
                row[0] for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            }
            has_sources = "literature_sources" in tables
            if has_sources:
                sql = """SELECT q.*,
                                 s.project_id AS source_project_id,
                                 s.metadata_json AS source_metadata_json
                          FROM annotation_intake_queue q
                          LEFT JOIN literature_sources s ON s.id=q.source_id
                          WHERE q.status='PENDING' AND q.quality_status='AUTO_READY'"""
            else:
                sql = """SELECT q.* FROM annotation_intake_queue q
                          WHERE q.status='PENDING' AND q.quality_status='AUTO_READY'"""
            params = []
            if not include_all_projects:
                sql += " AND q.project_id=?"
                params.append(project_id)
            sql += " ORDER BY q.created_at DESC,q.id DESC LIMIT ?"
            params.append(max(1, min(int(limit), 5000)))
            rows = [dict(row) for row in conn.execute(sql, params).fetchall()]

        from scholar_rsi.services.paper_family_identity import paper_family_id_from_path
        cases = []
        for row in rows:
            quote = str(row.get("quoted_text") or "").strip()
            comment = str(row.get("comment_text") or "").strip()
            if len(quote) < self.MIN_QUOTE_CHARS or len(comment) < self.MIN_COMMENT_CHARS:
                continue
            raw = {}
            try:
                raw = json.loads(row.get("raw_json") or "{}")
            except (TypeError, ValueError):
                pass
            metadata = {}
            try:
                metadata = json.loads(row.get("source_metadata_json") or "{}")
            except (TypeError, ValueError):
                pass
            source_project_id = str(row.get("source_project_id") or row.get("project_id") or "")
            family_id = paper_family_id_from_path(
                source_project_id, str(metadata.get("original_path") or "")
            )
            category = str(raw.get("category") or raw.get("provisional_category") or "OTHER").upper()
            cases.append({
                "id": "p3-auto:" + str(row["id"]),
                "project_id": row.get("project_id"),
                "quote": quote,
                "comment": comment,
                "category": category,
                "rationale": "Machine-extracted mentor annotation; weak supervision, not human-verified.",
                "requested_action": "Infer a conservative revision objective; preserve source evidence.",
                "evidence_kind": "AUTO_EXTRACTED_P3",
                "anchor_context": row.get("anchor_context") or "",
                "anchor_confidence": row.get("anchor_confidence", 0),
                "source_id": row.get("source_id"),
                "source_sha256": row.get("source_sha256") or "",
                "page_number": row.get("page_number"),
                "source_title": row.get("source_title") or "",
                "paper_family_id": family_id,
            })
        return cases
