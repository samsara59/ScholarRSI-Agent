"""Persistence layer for P8 Mentor Critic and shared RSI experience records."""

from __future__ import annotations

import json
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


class CriticRepository:
    """All P8 SQL and transaction boundaries, using the existing core DB."""

    def __init__(self, database):
        self.db = database

    @staticmethod
    def _decode(row, json_fields=()):
        if row is None:
            return None
        item = dict(row)
        for field, fallback in json_fields:
            item[field] = _load(item.pop(field + "_json", None), fallback)
        return item

    def add_annotation(self, *, project_id: str, manuscript_id: str,
                       comment: str, section_key: str = "", section_id: str | None = None,
                       paragraph_index: int | None = None, paragraph_locator: str = "",
                       manuscript_version_no: int = 0, source_type: str = "HUMAN",
                       source_name: str = "", source_sha256: str = "",
                       source_locator: str = "", quote: str = "", category: str = "OTHER",
                       rationale: str = "", requested_action: str = "", status: str = "PENDING",
                       provenance: dict | None = None, legacy_artifact_id: str | None = None) -> dict:
        comment = str(comment or "").strip()
        if not comment:
            raise ValueError("批注内容不能为空")
        status = (status or "PENDING").upper()
        if status not in {"PENDING", "CONFIRMED", "REJECTED", "RESOLVED", "REOPENED"}:
            raise ValueError(f"不支持的批注状态：{status}")
        annotation_id = str(uuid.uuid4())
        stamp = _now()
        with self.db.transaction() as conn:
            manuscript = conn.execute(
                "SELECT project_id FROM manuscripts WHERE id=? AND archived_at IS NULL",
                (manuscript_id,),
            ).fetchone()
            if manuscript is None:
                raise KeyError(manuscript_id)
            if manuscript["project_id"] != project_id:
                raise ValueError("批注与稿件不属于同一个科研项目")
            if section_id:
                section = conn.execute(
                    "SELECT id,section_key FROM manuscript_sections WHERE id=? AND manuscript_id=?",
                    (section_id, manuscript_id),
                ).fetchone()
                if section is None:
                    raise ValueError("章节不属于当前稿件")
                section_key = section["section_key"]
            elif section_key:
                section = conn.execute(
                    "SELECT id FROM manuscript_sections WHERE manuscript_id=? AND section_key=?",
                    (manuscript_id, section_key),
                ).fetchone()
                if section is None:
                    raise ValueError(f"稿件章节不存在：{section_key}")
                section_id = section["id"]
            conn.execute(
                """
                INSERT INTO mentor_annotations(
                    id,project_id,manuscript_id,section_id,section_key,paragraph_index,
                    paragraph_locator,manuscript_version_no,source_type,source_name,
                    source_sha256,source_locator,quote,comment,category,rationale,
                    requested_action,status,legacy_artifact_id,provenance_json,created_at,updated_at
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    annotation_id, project_id, manuscript_id, section_id, section_key,
                    paragraph_index, paragraph_locator, int(manuscript_version_no),
                    source_type, source_name, source_sha256, source_locator, quote,
                    comment, category or "OTHER", rationale, requested_action, status,
                    legacy_artifact_id, _json(provenance or {}), stamp, stamp,
                ),
            )
            row = conn.execute("SELECT * FROM mentor_annotations WHERE id=?", (annotation_id,)).fetchone()
        item = dict(row)
        item["provenance"] = _load(item.pop("provenance_json"), {})
        return item

    def list_annotations(self, project_id: str, *, manuscript_id: str | None = None,
                         status: str | None = None, limit: int = 500) -> list[dict]:
        if not project_id:
            return []
        sql = "SELECT * FROM mentor_annotations WHERE project_id=?"
        params: list[Any] = [project_id]
        if manuscript_id:
            sql += " AND manuscript_id=?"
            params.append(manuscript_id)
        if status and status.upper() != "ALL":
            sql += " AND status=?"
            params.append(status.upper())
        sql += " ORDER BY created_at DESC,id DESC LIMIT ?"
        params.append(max(1, min(int(limit), 5000)))
        with self.db.read() as conn:
            rows = conn.execute(sql, params).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["provenance"] = _load(item.pop("provenance_json"), {})
            result.append(item)
        return result

    def get_annotation(self, annotation_id: str) -> dict | None:
        with self.db.read() as conn:
            row = conn.execute("SELECT * FROM mentor_annotations WHERE id=?", (annotation_id,)).fetchone()
        if row is None:
            return None
        item = dict(row)
        item["provenance"] = _load(item.pop("provenance_json"), {})
        return item

    def update_annotation(self, annotation_id: str, *, status: str | None = None,
                          rationale: str | None = None, requested_action: str | None = None) -> dict:
        allowed = {"PENDING", "CONFIRMED", "REJECTED", "RESOLVED", "REOPENED"}
        updates, params = [], []
        if status is not None:
            status = status.upper()
            if status not in allowed:
                raise ValueError(f"不支持的批注状态：{status}")
            updates.append("status=?")
            params.append(status)
        if rationale is not None:
            updates.append("rationale=?")
            params.append(rationale)
        if requested_action is not None:
            updates.append("requested_action=?")
            params.append(requested_action)
        if not updates:
            raise ValueError("没有提供需要更新的字段")
        updates.append("updated_at=?")
        params.extend([_now(), annotation_id])
        with self.db.transaction() as conn:
            cur = conn.execute(
                f"UPDATE mentor_annotations SET {','.join(updates)} WHERE id=?",
                params,
            )
            if cur.rowcount != 1:
                raise KeyError(annotation_id)
            row = conn.execute("SELECT * FROM mentor_annotations WHERE id=?", (annotation_id,)).fetchone()
        item = dict(row)
        item["provenance"] = _load(item.pop("provenance_json"), {})
        return item

    def create_review(self, *, project_id: str, manuscript_id: str, section_id: str | None,
                      section_key: str, version_no: int, provider: str, model: str,
                      input_sha256: str, overall_score: float | None, summary: str,
                      dimensions: dict, findings: list[dict], status: str = "PENDING_REVIEW") -> dict:
        review_id = str(uuid.uuid4())
        stamp = _now()
        status = status.upper()
        if status not in {"PENDING_REVIEW", "APPROVED", "REJECTED", "FAILED"}:
            raise ValueError("无效的批判评估状态")
        with self.db.transaction() as conn:
            manuscript = conn.execute(
                "SELECT project_id FROM manuscripts WHERE id=? AND archived_at IS NULL",
                (manuscript_id,),
            ).fetchone()
            if manuscript is None:
                raise KeyError(manuscript_id)
            if manuscript["project_id"] != project_id:
                raise ValueError("批判评估与稿件不属于同一个科研项目")
            conn.execute(
                """
                INSERT INTO critic_reviews(
                    id,project_id,manuscript_id,section_id,section_key,version_no,
                    provider,model,input_sha256,overall_score,summary,dimensions_json,
                    findings_json,status,created_at
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    review_id, project_id, manuscript_id, section_id, section_key,
                    int(version_no), provider, model, input_sha256, overall_score,
                    summary, _json(dimensions or {}), _json(findings or []), status, stamp,
                ),
            )
            for finding in findings:
                conn.execute(
                    """
                    INSERT INTO critic_findings(
                        id,review_id,project_id,manuscript_id,section_id,section_key,
                        paragraph_index,paragraph_text,quote,category,severity,rationale,
                        recommendation,evidence_json,confidence,grounding_status,status,created_at
                    ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                    """,
                    (
                        finding["id"], review_id, project_id, manuscript_id, section_id,
                        section_key, int(finding.get("paragraph_index", 0)),
                        finding.get("paragraph_text", ""), finding.get("quote", ""),
                        finding.get("category", "OTHER"), finding.get("severity", "MEDIUM"),
                        finding.get("rationale", ""), finding.get("recommendation", ""),
                        _json(finding.get("evidence", [])), float(finding.get("confidence", 0)),
                        finding.get("grounding_status", "UNVERIFIED"), "OPEN", stamp,
                    ),
                )
            if overall_score is not None:
                conn.execute(
                    """
                    INSERT INTO manuscript_score_snapshots(
                        id,project_id,manuscript_id,version_no,review_id,overall_score,
                        rubric_json,dimensions_json,evaluator,created_at
                    ) VALUES(?,?,?,?,?,?,?,?,?,?)
                    """,
                    (
                        str(uuid.uuid4()), project_id, manuscript_id, int(version_no),
                        review_id, float(overall_score), _json({"scale": "0-100"}),
                        _json(dimensions or {}), f"{provider}:{model}", stamp,
                    ),
                )
            row = conn.execute("SELECT * FROM critic_reviews WHERE id=?", (review_id,)).fetchone()
            finding_rows = conn.execute(
                "SELECT * FROM critic_findings WHERE review_id=? ORDER BY paragraph_index,id",
                (review_id,),
            ).fetchall()
        item = dict(row)
        item["dimensions"] = _load(item.pop("dimensions_json"), {})
        item["findings"] = []
        for finding_row in finding_rows:
            finding_item = dict(finding_row)
            finding_item["evidence"] = _load(finding_item.pop("evidence_json"), [])
            item["findings"].append(finding_item)
        return item

    def get_review(self, review_id: str) -> dict | None:
        with self.db.read() as conn:
            row = conn.execute("SELECT * FROM critic_reviews WHERE id=?", (review_id,)).fetchone()
            if row is None:
                return None
            findings = conn.execute(
                "SELECT * FROM critic_findings WHERE review_id=? ORDER BY paragraph_index,id",
                (review_id,),
            ).fetchall()
        item = dict(row)
        item["dimensions"] = _load(item.pop("dimensions_json"), {})
        item["findings"] = []
        for finding in findings:
            value = dict(finding)
            value["evidence"] = _load(value.pop("evidence_json"), [])
            item["findings"].append(value)
        return item

    def list_reviews(self, project_id: str, manuscript_id: str | None = None,
                     limit: int = 100) -> list[dict]:
        if not project_id:
            return []
        sql = "SELECT * FROM critic_reviews WHERE project_id=?"
        params: list[Any] = [project_id]
        if manuscript_id:
            sql += " AND manuscript_id=?"
            params.append(manuscript_id)
        sql += " ORDER BY created_at DESC,id DESC LIMIT ?"
        params.append(max(1, min(int(limit), 1000)))
        with self.db.read() as conn:
            rows = conn.execute(sql, params).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["dimensions"] = _load(item.pop("dimensions_json"), {})
            item["findings"] = _load(item.pop("findings_json"), [])
            result.append(item)
        return result

    def review_status(self, review_id: str, status: str, reviewer_note: str = "") -> dict:
        status = status.upper()
        if status not in {"APPROVED", "REJECTED"}:
            raise ValueError("批判结果只能被批准或拒绝")
        with self.db.transaction() as conn:
            cur = conn.execute(
                "UPDATE critic_reviews SET status=?,reviewer_note=?,reviewed_at=? WHERE id=?",
                (status, reviewer_note, _now(), review_id),
            )
            if cur.rowcount != 1:
                raise KeyError(review_id)
            row = conn.execute("SELECT * FROM critic_reviews WHERE id=?", (review_id,)).fetchone()
        item = dict(row)
        item["dimensions"] = _load(item.pop("dimensions_json"), {})
        item["findings"] = _load(item.pop("findings_json"), [])
        return item

    def list_findings(self, review_id: str, *, grounded_only: bool = False) -> list[dict]:
        sql = "SELECT * FROM critic_findings WHERE review_id=?"
        if grounded_only:
            sql += " AND grounding_status='GROUNDED'"
        sql += " ORDER BY paragraph_index,id"
        with self.db.read() as conn:
            rows = conn.execute(sql, (review_id,)).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["evidence"] = _load(item.pop("evidence_json"), [])
            result.append(item)
        return result

    def create_revision_task(self, *, project_id: str, manuscript_id: str,
                             section_id: str | None, section_key: str, title: str,
                             description: str, priority: str = "MEDIUM",
                             finding_id: str | None = None,
                             annotation_id: str | None = None,
                             source_version_no: int = 0, status: str = "PROPOSED") -> dict:
        task_id, stamp = str(uuid.uuid4()), _now()
        priority, status = priority.upper(), status.upper()
        if priority not in {"LOW", "MEDIUM", "HIGH", "CRITICAL"}:
            raise ValueError("无效的任务优先级")
        if status not in {"PROPOSED", "OPEN", "IN_PROGRESS", "NEEDS_REVIEW", "RESOLVED", "REJECTED", "REOPENED"}:
            raise ValueError("无效的修订任务状态")
        with self.db.transaction() as conn:
            manuscript = conn.execute(
                "SELECT project_id FROM manuscripts WHERE id=? AND archived_at IS NULL",
                (manuscript_id,),
            ).fetchone()
            if manuscript is None:
                raise KeyError(manuscript_id)
            if manuscript["project_id"] != project_id:
                raise ValueError("修订任务与稿件不属于同一个科研项目")
            if finding_id:
                existing = conn.execute(
                    "SELECT * FROM revision_tasks WHERE finding_id=?", (finding_id,)
                ).fetchone()
                if existing:
                    return dict(existing)
            conn.execute(
                """
                INSERT INTO revision_tasks(
                    id,project_id,manuscript_id,finding_id,annotation_id,section_id,
                    section_key,title,description,priority,status,source_version_no,
                    created_at,updated_at
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    task_id, project_id, manuscript_id, finding_id, annotation_id,
                    section_id, section_key, title, description, priority, status,
                    int(source_version_no), stamp, stamp,
                ),
            )
            row = conn.execute("SELECT * FROM revision_tasks WHERE id=?", (task_id,)).fetchone()
        return dict(row)

    def list_revision_tasks(self, project_id: str, *, manuscript_id: str | None = None,
                            status: str | None = None, limit: int = 500) -> list[dict]:
        if not project_id:
            return []
        sql = "SELECT * FROM revision_tasks WHERE project_id=?"
        params: list[Any] = [project_id]
        if manuscript_id:
            sql += " AND manuscript_id=?"
            params.append(manuscript_id)
        if status and status.upper() != "ALL":
            sql += " AND status=?"
            params.append(status.upper())
        sql += " ORDER BY CASE priority WHEN 'CRITICAL' THEN 0 WHEN 'HIGH' THEN 1 WHEN 'MEDIUM' THEN 2 ELSE 3 END, created_at DESC LIMIT ?"
        params.append(max(1, min(int(limit), 5000)))
        with self.db.read() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [dict(row) for row in rows]

    def get_revision_task(self, task_id: str) -> dict | None:
        with self.db.read() as conn:
            row = conn.execute("SELECT * FROM revision_tasks WHERE id=?", (task_id,)).fetchone()
        return dict(row) if row else None

    def update_revision_task(self, task_id: str, *, status: str | None = None,
                             resolution_note: str | None = None,
                             target_version_no: int | None = None,
                             revised_content_sha256: str | None = None) -> dict:
        allowed = {"PROPOSED", "OPEN", "IN_PROGRESS", "NEEDS_REVIEW", "RESOLVED", "REJECTED", "REOPENED"}
        updates, params = [], []
        if status is not None:
            status = status.upper()
            if status not in allowed:
                raise ValueError("无效的修订任务状态")
            updates.append("status=?")
            params.append(status)
        if resolution_note is not None:
            updates.append("resolution_note=?")
            params.append(resolution_note)
        if target_version_no is not None:
            updates.append("target_version_no=?")
            params.append(int(target_version_no))
        if revised_content_sha256 is not None:
            updates.append("revised_content_sha256=?")
            params.append(revised_content_sha256)
        if not updates:
            raise ValueError("没有提供修订任务更新字段")
        stamp = _now()
        updates.append("updated_at=?")
        params.append(stamp)
        if status is not None and status == "RESOLVED":
            updates.append("completed_at=?")
            params.append(stamp)
        params.append(task_id)
        with self.db.transaction() as conn:
            cur = conn.execute(f"UPDATE revision_tasks SET {','.join(updates)} WHERE id=?", params)
            if cur.rowcount != 1:
                raise KeyError(task_id)
            row = conn.execute("SELECT * FROM revision_tasks WHERE id=?", (task_id,)).fetchone()
        return dict(row)

    def save_score(self, *, project_id: str, manuscript_id: str, version_no: int,
                   review_id: str | None, overall_score: float, rubric: dict,
                   dimensions: dict, evaluator: str) -> dict:
        if not 0 <= float(overall_score) <= 100:
            raise ValueError("总评分必须在 0 到 100 之间")
        score_id, stamp = str(uuid.uuid4()), _now()
        with self.db.transaction() as conn:
            manuscript = conn.execute(
                "SELECT project_id FROM manuscripts WHERE id=? AND archived_at IS NULL",
                (manuscript_id,),
            ).fetchone()
            if manuscript is None:
                raise KeyError(manuscript_id)
            if manuscript["project_id"] != project_id:
                raise ValueError("评分与稿件不属于同一个科研项目")
            conn.execute(
                """
                INSERT INTO manuscript_score_snapshots(
                    id,project_id,manuscript_id,version_no,review_id,overall_score,
                    rubric_json,dimensions_json,evaluator,created_at
                ) VALUES(?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    score_id, project_id, manuscript_id, int(version_no), review_id,
                    float(overall_score), _json(rubric or {}), _json(dimensions or {}),
                    evaluator, stamp,
                ),
            )
            row = conn.execute("SELECT * FROM manuscript_score_snapshots WHERE id=?", (score_id,)).fetchone()
        item = dict(row)
        item["rubric"] = _load(item.pop("rubric_json"), {})
        item["dimensions"] = _load(item.pop("dimensions_json"), {})
        return item

    def list_scores(self, project_id: str, manuscript_id: str) -> list[dict]:
        with self.db.read() as conn:
            rows = conn.execute(
                "SELECT * FROM manuscript_score_snapshots WHERE project_id=? AND manuscript_id=? ORDER BY version_no,created_at",
                (project_id, manuscript_id),
            ).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["rubric"] = _load(item.pop("rubric_json"), {})
            item["dimensions"] = _load(item.pop("dimensions_json"), {})
            result.append(item)
        return result

    def add_feedback_example(self, *, project_id: str, manuscript_id: str,
                             source_type: str, source_record_id: str,
                             section_key: str, input_text: str, target_text: str,
                             label: dict, provenance: dict) -> dict:
        if not input_text.strip() or not target_text.strip():
            raise ValueError("训练候选必须同时包含输入和目标文本")
        example_id, stamp = str(uuid.uuid4()), _now()
        with self.db.transaction() as conn:
            manuscript = conn.execute(
                "SELECT project_id FROM manuscripts WHERE id=? AND archived_at IS NULL",
                (manuscript_id,),
            ).fetchone()
            if manuscript is None:
                raise KeyError(manuscript_id)
            if manuscript["project_id"] != project_id:
                raise ValueError("反馈样本与稿件不属于同一个科研项目")
            existing = conn.execute(
                "SELECT * FROM feedback_dataset_examples WHERE source_type=? AND source_record_id=?",
                (source_type, source_record_id),
            ).fetchone()
            if existing:
                return dict(existing)
            conn.execute(
                """
                INSERT INTO feedback_dataset_examples(
                    id,project_id,manuscript_id,source_type,source_record_id,section_key,
                    input_text,target_text,label_json,provenance_json,quality_status,created_at
                ) VALUES(?,?,?,?,?,?,?,?,?,?, 'PENDING',?)
                """,
                (
                    example_id, project_id, manuscript_id, source_type, source_record_id,
                    section_key, input_text, target_text, _json(label or {}),
                    _json(provenance or {}), stamp,
                ),
            )
            row = conn.execute("SELECT * FROM feedback_dataset_examples WHERE id=?", (example_id,)).fetchone()
        item = dict(row)
        item["label"] = _load(item.pop("label_json"), {})
        item["provenance"] = _load(item.pop("provenance_json"), {})
        return item

    def list_feedback_examples(self, project_id: str, *, status: str = "ALL",
                               limit: int = 1000) -> list[dict]:
        if not project_id:
            return []
        sql = "SELECT * FROM feedback_dataset_examples WHERE project_id=?"
        params: list[Any] = [project_id]
        if status.upper() != "ALL":
            sql += " AND quality_status=?"
            params.append(status.upper())
        sql += " ORDER BY created_at DESC,id DESC LIMIT ?"
        params.append(max(1, min(int(limit), 5000)))
        with self.db.read() as conn:
            rows = conn.execute(sql, params).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["label"] = _load(item.pop("label_json"), {})
            item["provenance"] = _load(item.pop("provenance_json"), {})
            result.append(item)
        return result

    def review_feedback_example(self, example_id: str, *, status: str, reviewer: str) -> dict:
        status = status.upper()
        if status not in {"APPROVED", "REJECTED"}:
            raise ValueError("训练样本只能批准或拒绝")
        with self.db.transaction() as conn:
            cur = conn.execute(
                "UPDATE feedback_dataset_examples SET quality_status=?,reviewer=?,reviewed_at=? WHERE id=?",
                (status, reviewer, _now(), example_id),
            )
            if cur.rowcount != 1:
                raise KeyError(example_id)
            row = conn.execute("SELECT * FROM feedback_dataset_examples WHERE id=?", (example_id,)).fetchone()
        item = dict(row)
        item["label"] = _load(item.pop("label_json"), {})
        item["provenance"] = _load(item.pop("provenance_json"), {})
        return item

    def record_experience(self, *, project_id: str | None, stage: str, agent_name: str,
                          experience_type: str, title: str, lesson: str,
                          context: dict | None = None, action: dict | None = None,
                          outcome: dict | None = None, evidence: list | None = None,
                          confidence: float = 0.5, quality_status: str = "PENDING",
                          sharing_scope: str = "PROJECT_ONLY", source_entity_type: str = "",
                          source_entity_id: str = "") -> dict:
        if not 0 <= float(confidence) <= 1:
            raise ValueError("经验置信度必须在 0 到 1 之间")
        quality_status = quality_status.upper()
        sharing_scope = sharing_scope.upper()
        if quality_status not in {"PENDING", "APPROVED", "REJECTED"}:
            raise ValueError("无效的经验审核状态")
        if sharing_scope not in {"PROJECT_ONLY", "GLOBAL_CANDIDATE", "GLOBAL_APPROVED"}:
            raise ValueError("无效的经验共享范围")
        if not project_id:
            raise ValueError("经验记录必须保留来源 project_id")
        record_id, stamp = str(uuid.uuid4()), _now()
        with self.db.transaction() as conn:
            if project_id and not conn.execute("SELECT 1 FROM projects WHERE id=?", (project_id,)).fetchone():
                raise KeyError(project_id)
            if source_entity_type and source_entity_id:
                existing = conn.execute(
                    "SELECT * FROM experience_records WHERE source_entity_type=? AND source_entity_id=?",
                    (source_entity_type, source_entity_id),
                ).fetchone()
                if existing:
                    if existing["project_id"] != project_id:
                        raise ValueError("经验来源标识已被其他项目占用")
                    return self._decode(existing, (("context", {}), ("action", {}), ("outcome", {}), ("evidence", [])))
            conn.execute(
                """
                INSERT INTO experience_records(
                    id,project_id,scope,stage,agent_name,experience_type,title,lesson,
                    context_json,action_json,outcome_json,evidence_json,confidence,
                    quality_status,sharing_scope,source_entity_type,source_entity_id,created_at
                ) VALUES(?,?,'PROJECT',?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    record_id, project_id, stage, agent_name, experience_type, title, lesson,
                    _json(context or {}), _json(action or {}), _json(outcome or {}),
                    _json(evidence or []), float(confidence), quality_status, sharing_scope,
                    source_entity_type, source_entity_id, stamp,
                ),
            )
            row = conn.execute("SELECT * FROM experience_records WHERE id=?", (record_id,)).fetchone()
        return self._decode(row, (("context", {}), ("action", {}), ("outcome", {}), ("evidence", [])))

    def list_experiences(self, project_id: str, *, include_approved_global: bool = True,
                         experience_type: str | None = None, limit: int = 500) -> list[dict]:
        if not project_id:
            return []
        if include_approved_global:
            sql = "SELECT * FROM experience_records WHERE (project_id=? OR (scope='GLOBAL' AND quality_status='APPROVED' AND sharing_scope='GLOBAL_APPROVED'))"
        else:
            sql = "SELECT * FROM experience_records WHERE project_id=?"
        params: list[Any] = [project_id]
        if experience_type:
            sql += " AND experience_type=?"
            params.append(experience_type)
        sql += " ORDER BY created_at DESC,id DESC LIMIT ?"
        params.append(max(1, min(int(limit), 5000)))
        with self.db.read() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [self._decode(row, (("context", {}), ("action", {}), ("outcome", {}), ("evidence", []))) for row in rows]

    def review_experience(self, record_id: str, *, status: str, reviewer: str,
                          share_globally: bool = False) -> dict:
        status = status.upper()
        if status not in {"APPROVED", "REJECTED"}:
            raise ValueError("经验只能批准或拒绝")
        sharing = "GLOBAL_APPROVED" if status == "APPROVED" and share_globally else "PROJECT_ONLY"
        with self.db.transaction() as conn:
            cur = conn.execute(
                "UPDATE experience_records SET quality_status=?,scope=?,sharing_scope=?,reviewed_at=?,reviewed_by=? WHERE id=?",
                (status, "GLOBAL" if share_globally and status == "APPROVED" else "PROJECT", sharing, _now(), reviewer, record_id),
            )
            if cur.rowcount != 1:
                raise KeyError(record_id)
            row = conn.execute("SELECT * FROM experience_records WHERE id=?", (record_id,)).fetchone()
        return self._decode(row, (("context", {}), ("action", {}), ("outcome", {}), ("evidence", [])))

    def record_trace(self, *, project_id: str | None, stage: str, agent_name: str,
                     provider: str = "", model: str = "", prompt_version: str = "",
                     workflow_version: str = "", input_sha256: str = "",
                     output_sha256: str = "", status: str = "COMPLETED",
                     metrics: dict | None = None, error: dict | None = None,
                     started_at: str | None = None, completed_at: str | None = None) -> dict:
        trace_id = str(uuid.uuid4())
        started_at = started_at or _now()
        with self.db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO agent_execution_traces(
                    id,project_id,stage,agent_name,provider,model,prompt_version,
                    workflow_version,input_sha256,output_sha256,status,metrics_json,
                    error_json,started_at,completed_at
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    trace_id, project_id, stage, agent_name, provider, model,
                    prompt_version, workflow_version, input_sha256, output_sha256,
                    status, _json(metrics or {}), _json(error or {}), started_at, completed_at,
                ),
            )
            row = conn.execute("SELECT * FROM agent_execution_traces WHERE id=?", (trace_id,)).fetchone()
        item = dict(row)
        item["metrics"] = _load(item.pop("metrics_json"), {})
        item["error"] = _load(item.pop("error_json"), {})
        return item

    def list_traces(self, project_id: str, *, stage: str | None = None, limit: int = 500) -> list[dict]:
        sql = "SELECT * FROM agent_execution_traces WHERE project_id=?"
        params: list[Any] = [project_id]
        if stage:
            sql += " AND stage=?"
            params.append(stage)
        sql += " ORDER BY started_at DESC,id DESC LIMIT ?"
        params.append(max(1, min(int(limit), 5000)))
        with self.db.read() as conn:
            rows = conn.execute(sql, params).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["metrics"] = _load(item.pop("metrics_json"), {})
            item["error"] = _load(item.pop("error_json"), {})
            result.append(item)
        return result

    def register_evolution_candidate(self, *, project_id: str | None, candidate_type: str,
                                     target_key: str, baseline_version: str = "",
                                     candidate_version: str = "", change: dict | None = None,
                                     rationale: str = "") -> dict:
        candidate_type = candidate_type.upper()
        allowed = {"PROMPT", "WORKFLOW", "EVALUATOR", "MODEL", "ARCHITECTURE", "POLICY"}
        if candidate_type not in allowed:
            raise ValueError("不支持的进化候选类型")
        candidate_id, stamp = str(uuid.uuid4()), _now()
        with self.db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO evolution_candidates(
                    id,project_id,candidate_type,target_key,baseline_version,
                    candidate_version,change_json,rationale,status,created_at,updated_at
                ) VALUES(?,?,?,?,?,?,?,?,'DRAFT',?,?)
                """,
                (
                    candidate_id, project_id, candidate_type, target_key,
                    baseline_version, candidate_version, _json(change or {}),
                    rationale, stamp, stamp,
                ),
            )
            row = conn.execute("SELECT * FROM evolution_candidates WHERE id=?", (candidate_id,)).fetchone()
        item = dict(row)
        item["change"] = _load(item.pop("change_json"), {})
        return item

    def evaluate_evolution_candidate(self, candidate_id: str, *, evaluator: str,
                                     suite_name: str, baseline_metrics: dict,
                                     candidate_metrics: dict, decision: str,
                                     evidence: list | None = None) -> dict:
        decision = decision.upper()
        if decision not in {"PASS", "FAIL", "INCONCLUSIVE"}:
            raise ValueError("评估结论必须为 PASS、FAIL 或 INCONCLUSIVE")
        evaluation_id, stamp = str(uuid.uuid4()), _now()
        with self.db.transaction() as conn:
            candidate = conn.execute("SELECT id FROM evolution_candidates WHERE id=?", (candidate_id,)).fetchone()
            if candidate is None:
                raise KeyError(candidate_id)
            conn.execute(
                """
                INSERT INTO evolution_evaluations(
                    id,candidate_id,evaluator,suite_name,baseline_metrics_json,
                    candidate_metrics_json,decision,evidence_json,created_at
                ) VALUES(?,?,?,?,?,?,?,?,?)
                """,
                (
                    evaluation_id, candidate_id, evaluator, suite_name,
                    _json(baseline_metrics or {}), _json(candidate_metrics or {}),
                    decision, _json(evidence or []), stamp,
                ),
            )
            next_status = "PENDING_EVALUATION" if decision == "INCONCLUSIVE" else ("APPROVED" if decision == "PASS" else "REJECTED")
            conn.execute(
                "UPDATE evolution_candidates SET status=?,updated_at=? WHERE id=?",
                (next_status, stamp, candidate_id),
            )
            row = conn.execute("SELECT * FROM evolution_evaluations WHERE id=?", (evaluation_id,)).fetchone()
        item = dict(row)
        item["baseline_metrics"] = _load(item.pop("baseline_metrics_json"), {})
        item["candidate_metrics"] = _load(item.pop("candidate_metrics_json"), {})
        item["evidence"] = _load(item.pop("evidence_json"), [])
        return item

    def create_system_release(self, *, version_tag: str, manifest: dict,
                              metrics: dict | None = None, notes: str = "") -> dict:
        release_id, stamp = str(uuid.uuid4()), _now()
        with self.db.transaction() as conn:
            conn.execute(
                "INSERT INTO system_release_versions(id,version_tag,status,manifest_json,metrics_json,notes,created_at) VALUES(?,?,'CANDIDATE',?,?,?,?)",
                (release_id, version_tag, _json(manifest or {}), _json(metrics or {}), notes, stamp),
            )
            row = conn.execute("SELECT * FROM system_release_versions WHERE id=?", (release_id,)).fetchone()
        item = dict(row)
        item["manifest"] = _load(item.pop("manifest_json"), {})
        item["metrics"] = _load(item.pop("metrics_json"), {})
        return item
