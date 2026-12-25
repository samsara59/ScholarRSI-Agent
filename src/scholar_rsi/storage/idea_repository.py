"""Persistence for P5 research gaps, append-only idea versions and BATTLE runs."""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime, timezone
from typing import Any


class ConcurrentIdeaUpdateError(RuntimeError):
    """Raised when a caller tries to edit a stale idea version."""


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


def _decode(row) -> dict | None:
    if row is None:
        return None
    item = dict(row)
    for field, target, default in (
        ("result_json", "result", {}),
        ("evidence_packet_json", "evidence_packet", {"evidence": []}),
        ("content_json", "content", {}),
        ("generation_meta_json", "generation_meta", {}),
        ("support_json", "support", {}),
        ("opposition_json", "opposition", {}),
        ("judge_json", "judge", {}),
        ("retrieval_metadata_json", "retrieval_metadata", {}),
    ):
        if field in item:
            item[target] = _load(item.pop(field), default)
    return item


class IdeaRepository:
    """All P5 SQL is isolated here; services and GUI never issue SQL."""

    def __init__(self, database):
        self.db = database

    def migrate_legacy_artifacts(self) -> int:
        """Import P1/P2 idea_candidate artifacts once; retain the original rows."""
        migrated = 0
        with self.db.transaction() as conn:
            rows = conn.execute(
                "SELECT * FROM artifacts WHERE artifact_type='idea_candidate' "
                "AND project_id IS NOT NULL AND archived_at IS NULL ORDER BY created_at,id"
            ).fetchall()
            for row in rows:
                exists = conn.execute(
                    "SELECT 1 FROM research_ideas WHERE id=?", (row["id"],)
                ).fetchone()
                if exists:
                    continue
                payload = _load(row["payload_json"], {})
                if not isinstance(payload, dict):
                    payload = {"legacy_payload": payload}
                # P5 writes a compatibility artifact for old consumers. It is a
                # mirror, not a legacy Idea; never import it as a second Idea.
                if payload.get("p5_managed") or payload.get("p5_idea_id"):
                    continue
                title = str(payload.get("title") or row["title"] or "Legacy Idea").strip()
                content = {
                    "problem": str(payload.get("problem", "")),
                    "research_question": str(payload.get("problem", "")),
                    "hypothesis": str(payload.get("hypothesis", "")),
                    "contribution": str(payload.get("contribution", "")),
                    "novelty_claim": str(payload.get("novelty_claim", "")),
                    "minimal_methodological_delta": str(payload.get("methodological_delta", "")),
                    "scope": str(payload.get("scope", "")),
                    "legacy_fields": payload,
                    "evidence_status": "LEGACY_RECORD_NOT_EVIDENCE_VERIFIED",
                }
                version_id = _id()
                created_at = row["created_at"] or _now()
                conn.execute(
                    "INSERT INTO research_ideas(id,project_id,title,status,current_version_no,created_at,updated_at) "
                    "VALUES(?,?,?,'DRAFT',1,?,?)",
                    (row["id"], row["project_id"], title, created_at, row["updated_at"] or created_at),
                )
                conn.execute(
                    "INSERT INTO idea_versions(id,idea_id,version_no,title,content_json,evidence_packet_json,generation_meta_json,change_reason,created_at) "
                    "VALUES(?,?,1,?,?,?,?,'从 P1/P2 idea_candidate 迁移；保留原始 artifact。',?)",
                    (version_id, row["id"], title, _dump(content),
                     _dump({"project_id": row["project_id"], "evidence": []}),
                     _dump({"source": "LEGACY_P1_P2_ARTIFACT", "artifact_id": row["id"]}), created_at),
                )
                migrated += 1
        return migrated

    @staticmethod
    def _validate_evidence_links(conn, evidence_packet: dict, parent_id: str,
                                 parent_kind: str, project_id: str,
                                 role: str = "BACKGROUND") -> int:
        evidence = evidence_packet.get("evidence", []) if isinstance(evidence_packet, dict) else []
        if not isinstance(evidence, list):
            raise ValueError("证据包 evidence 必须是数组")
        count = 0
        for item in evidence:
            if not isinstance(item, dict):
                continue
            evidence_id = str(item.get("evidence_id", "")).strip()
            source_id = str(item.get("source_id", "")).strip()
            chunk_id = str(item.get("chunk_id", "")).strip()
            quote = str(item.get("quote", ""))
            if not evidence_id or not source_id or not chunk_id:
                raise ValueError("每条证据必须包含 evidence_id、source_id 和 chunk_id")
            chunk = conn.execute(
                "SELECT c.source_id,c.project_id FROM literature_chunks c WHERE c.id=?",
                (chunk_id,),
            ).fetchone()
            if (chunk is None or chunk["source_id"] != source_id
                    or chunk["project_id"] != project_id):
                raise ValueError(f"证据 {evidence_id} 的 chunk/source/project 关系无效")
            quote_hash = hashlib.sha256(quote.encode("utf-8")).hexdigest()
            if parent_kind == "idea_version":
                conn.execute(
                    "INSERT INTO idea_evidence_links(id,idea_version_id,evidence_id,source_id,chunk_id,evidence_role,quote_sha256,created_at) "
                    "VALUES(?,?,?,?,?,?,?,?)",
                    (_id(), parent_id, evidence_id, source_id, chunk_id, role, quote_hash, _now()),
                )
            else:
                conn.execute(
                    "INSERT INTO research_gap_evidence_links(id,gap_id,evidence_id,source_id,chunk_id,quote_sha256,created_at) "
                    "VALUES(?,?,?,?,?,?,?)",
                    (_id(), parent_id, evidence_id, source_id, chunk_id, quote_hash, _now()),
                )
            count += 1
        return count

    def create_gap(self, *, project_id: str, query: str, retrieval_mode: str,
                   llm_provider: str, llm_model: str, result: dict,
                   evidence_packet: dict) -> dict:
        gap_id, stamp = _id(), _now()
        with self.db.transaction() as conn:
            project = conn.execute(
                "SELECT id FROM projects WHERE id=? AND status='ACTIVE' AND archived_at IS NULL",
                (project_id,),
            ).fetchone()
            if project is None:
                raise KeyError(f"活动科研项目不存在：{project_id}")
            conn.execute(
                "INSERT INTO research_gaps(id,project_id,query,retrieval_mode,llm_provider,llm_model,status,result_json,evidence_packet_json,created_at,updated_at) "
                "VALUES(?,?,?,?,?,?,'GAP_PENDING_HUMAN_REVIEW',?,?,?,?)",
                (gap_id, project_id, query, retrieval_mode, llm_provider, llm_model,
                 _dump(result), _dump(evidence_packet), stamp, stamp),
            )
            self._validate_evidence_links(conn, evidence_packet, gap_id, "gap", project_id)
            conn.execute(
                "INSERT INTO events(id,project_id,event_type,entity_type,entity_id,payload_json,created_at) "
                "VALUES(?,?,?,?,?,?,?)",
                (_id(), project_id, "RESEARCH_GAP_DISCOVERED", "research_gap", gap_id,
                 _dump({"query": query, "evidence_count": len(evidence_packet.get("evidence", []))}), stamp),
            )
        return self.get_gap(gap_id)

    def get_gap(self, gap_id: str) -> dict | None:
        with self.db.read() as conn:
            row = conn.execute("SELECT * FROM research_gaps WHERE id=?", (gap_id,)).fetchone()
            return _decode(row)

    def list_gaps(self, project_id: str, *, limit: int = 100) -> list[dict]:
        with self.db.read() as conn:
            rows = conn.execute(
                "SELECT * FROM research_gaps WHERE project_id=? AND archived_at IS NULL "
                "ORDER BY created_at DESC,id DESC LIMIT ?",
                (project_id, max(1, min(int(limit), 500))),
            ).fetchall()
            return [_decode(row) for row in rows]

    def decide_gap(self, gap_id: str, *, decision: str, reviewer: str,
                   reason: str = "") -> dict:
        mapping = {"ACCEPT": "ACCEPTED", "REVISE": "NEEDS_REVISION", "REJECT": "REJECTED"}
        decision = str(decision).upper()
        if decision not in mapping:
            raise ValueError("gap decision 只能是 ACCEPT、REVISE 或 REJECT")
        reviewer = str(reviewer or "").strip()
        if not reviewer:
            raise ValueError("审核人不能为空")
        stamp = _now()
        with self.db.transaction() as conn:
            row = conn.execute(
                "SELECT project_id FROM research_gaps WHERE id=? AND archived_at IS NULL",
                (gap_id,),
            ).fetchone()
            if row is None:
                raise KeyError(gap_id)
            conn.execute(
                "INSERT INTO research_gap_decisions(id,project_id,gap_id,decision,reviewer,reason,created_at) "
                "VALUES(?,?,?,?,?,?,?)",
                (_id(), row["project_id"], gap_id, decision, reviewer, reason.strip(), stamp),
            )
            conn.execute(
                "UPDATE research_gaps SET status=?,updated_at=? WHERE id=?",
                (mapping[decision], stamp, gap_id),
            )
            conn.execute(
                "INSERT INTO events(id,project_id,event_type,entity_type,entity_id,payload_json,created_at) "
                "VALUES(?,?,?,?,?,?,?)",
                (_id(), row["project_id"], "RESEARCH_GAP_REVIEWED", "research_gap", gap_id,
                 _dump({"decision": decision, "reviewer": reviewer, "reason": reason}), stamp),
            )
        return self.get_gap(gap_id)

    def create_idea(self, *, project_id: str, title: str, content: dict,
                    evidence_packet: dict | None = None, generation_meta: dict | None = None,
                    status: str = "DRAFT", origin_gap_id: str | None = None,
                    change_reason: str = "初始版本") -> dict:
        title = str(title or "").strip()
        if not title:
            raise ValueError("Idea 标题不能为空")
        allowed = {"DRAFT", "GENERATED_PENDING_HUMAN_REVIEW"}
        if status not in allowed:
            raise ValueError(f"初始 Idea 状态必须是 {sorted(allowed)} 之一")
        idea_id, version_id, stamp = _id(), _id(), _now()
        packet = evidence_packet or {"project_id": project_id, "evidence": []}
        with self.db.transaction() as conn:
            project = conn.execute(
                "SELECT id FROM projects WHERE id=? AND status='ACTIVE' AND archived_at IS NULL",
                (project_id,),
            ).fetchone()
            if project is None:
                raise KeyError(f"活动科研项目不存在：{project_id}")
            if origin_gap_id:
                gap = conn.execute(
                    "SELECT project_id,status FROM research_gaps WHERE id=? AND archived_at IS NULL",
                    (origin_gap_id,),
                ).fetchone()
                if gap is None or gap["project_id"] != project_id:
                    raise ValueError("研究空白不存在或不属于当前项目")
                if gap["status"] != "ACCEPTED":
                    raise ValueError("必须先由人工接受研究空白，才能基于该空白生成 Idea")
            conn.execute(
                "INSERT INTO research_ideas(id,project_id,origin_gap_id,title,status,current_version_no,created_at,updated_at) "
                "VALUES(?,?,?,?,?,1,?,?)",
                (idea_id, project_id, origin_gap_id, title, status, stamp, stamp),
            )
            conn.execute(
                "INSERT INTO idea_versions(id,idea_id,version_no,title,content_json,evidence_packet_json,generation_meta_json,change_reason,created_at) "
                "VALUES(?,?,1,?,?,?,?,?,?)",
                (version_id, idea_id, title, _dump(content), _dump(packet),
                 _dump(generation_meta or {}), change_reason, stamp),
            )
            self._validate_evidence_links(conn, packet, version_id, "idea_version", project_id)
            conn.execute(
                "INSERT INTO events(id,project_id,event_type,entity_type,entity_id,payload_json,created_at) "
                "VALUES(?,?,?,?,?,?,?)",
                (_id(), project_id, "RESEARCH_IDEA_CREATED", "research_idea", idea_id,
                 _dump({"title": title, "status": status, "version_no": 1}), stamp),
            )
        return self.get_idea(idea_id)

    def create_version(self, idea_id: str, *, content: dict, title: str | None = None,
                       evidence_packet: dict | None = None, generation_meta: dict | None = None,
                       expected_version: int, change_reason: str) -> dict:
        if not str(change_reason or "").strip():
            raise ValueError("新版本必须填写修改原因")
        stamp, version_id = _now(), _id()
        with self.db.transaction() as conn:
            idea = conn.execute(
                "SELECT * FROM research_ideas WHERE id=? AND archived_at IS NULL",
                (idea_id,),
            ).fetchone()
            if idea is None:
                raise KeyError(idea_id)
            current = int(idea["current_version_no"])
            if current != int(expected_version):
                raise ConcurrentIdeaUpdateError(
                    f"Idea 已更新到 V{current}，当前编辑基于 V{expected_version}；请重新加载后再保存。"
                )
            next_version = current + 1
            previous = conn.execute(
                "SELECT * FROM idea_versions WHERE idea_id=? AND version_no=?",
                (idea_id, current),
            ).fetchone()
            new_title = str(title or previous["title"]).strip()
            if not new_title:
                raise ValueError("Idea 标题不能为空")
            packet = evidence_packet if evidence_packet is not None else _load(previous["evidence_packet_json"], {"evidence": []})
            conn.execute(
                "INSERT INTO idea_versions(id,idea_id,version_no,title,content_json,evidence_packet_json,generation_meta_json,change_reason,created_at) "
                "VALUES(?,?,?,?,?,?,?,?,?)",
                (version_id, idea_id, next_version, new_title, _dump(content), _dump(packet),
                 _dump(generation_meta or {}), change_reason.strip(), stamp),
            )
            self._validate_evidence_links(conn, packet, version_id, "idea_version", idea["project_id"])
            conn.execute(
                "UPDATE research_ideas SET title=?,current_version_no=?,status='DRAFT',updated_at=? WHERE id=?",
                (new_title, next_version, stamp, idea_id),
            )
            conn.execute(
                "INSERT INTO events(id,project_id,event_type,entity_type,entity_id,payload_json,created_at) "
                "VALUES(?,?,?,?,?,?,?)",
                (_id(), idea["project_id"], "RESEARCH_IDEA_VERSION_CREATED", "research_idea", idea_id,
                 _dump({"version_no": next_version, "change_reason": change_reason}), stamp),
            )
        return self.get_version(idea_id, next_version)

    def get_idea(self, idea_id: str) -> dict | None:
        with self.db.read() as conn:
            row = conn.execute(
                "SELECT i.*,v.id AS version_id,v.version_no,v.title AS version_title,"
                "v.content_json,v.evidence_packet_json,v.generation_meta_json,v.change_reason,v.created_at AS version_created_at "
                "FROM research_ideas i JOIN idea_versions v ON v.idea_id=i.id AND v.version_no=i.current_version_no "
                "WHERE i.id=?",
                (idea_id,),
            ).fetchone()
            if row is None:
                return None
            item = dict(row)
            item["content"] = _load(item.pop("content_json"), {})
            item["evidence_packet"] = _load(item.pop("evidence_packet_json"), {"evidence": []})
            item["generation_meta"] = _load(item.pop("generation_meta_json"), {})
            item["title"] = item.pop("version_title")
            item["version_no"] = int(item.pop("version_no"))
            item["version_id"] = item.pop("version_id")
            return item

    def list_ideas(self, project_id: str, *, limit: int = 200) -> list[dict]:
        with self.db.read() as conn:
            rows = conn.execute(
                "SELECT i.*,v.id AS version_id,v.version_no,v.title AS version_title,v.content_json "
                "FROM research_ideas i JOIN idea_versions v ON v.idea_id=i.id AND v.version_no=i.current_version_no "
                "WHERE i.project_id=? AND i.archived_at IS NULL ORDER BY i.updated_at DESC,i.id DESC LIMIT ?",
                (project_id, max(1, min(int(limit), 1000))),
            ).fetchall()
            result = []
            for row in rows:
                item = dict(row)
                item["title"] = item.pop("version_title")
                item["content"] = _load(item.pop("content_json"), {})
                item["version_id"] = item.pop("version_id")
                result.append(item)
            return result

    def get_version(self, idea_id: str, version_no: int) -> dict | None:
        with self.db.read() as conn:
            row = conn.execute(
                "SELECT * FROM idea_versions WHERE idea_id=? AND version_no=?",
                (idea_id, int(version_no)),
            ).fetchone()
            return _decode(row)

    def list_versions(self, idea_id: str) -> list[dict]:
        with self.db.read() as conn:
            rows = conn.execute(
                "SELECT * FROM idea_versions WHERE idea_id=? ORDER BY version_no DESC",
                (idea_id,),
            ).fetchall()
            return [_decode(row) for row in rows]

    def start_battle(self, *, project_id: str, idea_id: str, version_no: int,
                     retrieval_mode: str, llm_provider: str,
                     support_model: str, opposition_model: str, judge_model: str,
                     prompt_version: str, evidence_packet: dict,
                     retrieval_metadata: dict) -> dict:
        run_id, stamp = _id(), _now()
        with self.db.transaction() as conn:
            idea = conn.execute(
                "SELECT project_id FROM research_ideas WHERE id=? AND archived_at IS NULL",
                (idea_id,),
            ).fetchone()
            if idea is None or idea["project_id"] != project_id:
                raise ValueError("Idea 不存在或不属于当前项目")
            version = conn.execute(
                "SELECT id FROM idea_versions WHERE idea_id=? AND version_no=?",
                (idea_id, int(version_no)),
            ).fetchone()
            if version is None:
                raise KeyError(f"Idea V{version_no} 不存在")
            conn.execute(
                "INSERT INTO idea_battle_runs(id,project_id,idea_id,idea_version_id,status,retrieval_mode,llm_provider,support_model,opposition_model,judge_model,prompt_version,evidence_packet_json,retrieval_metadata_json,created_at) "
                "VALUES(?,?,?,?,'RUNNING',?,?,?,?,?,?,?,?,?)",
                (run_id, project_id, idea_id, version["id"], retrieval_mode, llm_provider,
                 support_model, opposition_model, judge_model, prompt_version,
                 _dump(evidence_packet), _dump(retrieval_metadata), stamp),
            )
        return self.get_battle(run_id)

    def complete_battle(self, run_id: str, *, support: dict, opposition: dict,
                        judge: dict, evidence_packet: dict,
                        retrieval_metadata: dict) -> dict:
        stamp = _now()
        with self.db.transaction() as conn:
            row = conn.execute(
                "SELECT b.project_id,b.idea_id,b.idea_version_id,b.status,v.version_no,i.current_version_no "
                "FROM idea_battle_runs b "
                "JOIN idea_versions v ON v.id=b.idea_version_id "
                "JOIN research_ideas i ON i.id=b.idea_id WHERE b.id=?",
                (run_id,),
            ).fetchone()
            if row is None or row["status"] != "RUNNING":
                raise ValueError("BATTLE 运行不存在或已结束")
            conn.execute(
                "UPDATE idea_battle_runs SET status='COMPLETED',support_json=?,opposition_json=?,judge_json=?,evidence_packet_json=?,retrieval_metadata_json=?,completed_at=? WHERE id=?",
                (_dump(support), _dump(opposition), _dump(judge), _dump(evidence_packet),
                 _dump(retrieval_metadata), stamp, run_id),
            )
            # A concurrent new version must not be overwritten by an older run's status.
            if int(row["version_no"]) == int(row["current_version_no"]):
                conn.execute(
                    "UPDATE research_ideas SET status='BATTLE_COMPLETED_PENDING_HUMAN_REVIEW',updated_at=? WHERE id=?",
                    (stamp, row["idea_id"]),
                )
            conn.execute(
                "INSERT INTO events(id,project_id,event_type,entity_type,entity_id,payload_json,created_at) "
                "VALUES(?,?,?,?,?,?,?)",
                (_id(), row["project_id"], "IDEA_BATTLE_COMPLETED", "idea_battle_run", run_id,
                 _dump({"idea_id": row["idea_id"], "verdict": judge.get("verdict"),
                        "citation_integrity": judge.get("citation_integrity")}), stamp),
            )
        return self.get_battle(run_id)

    def fail_battle(self, run_id: str, error_text: str) -> dict | None:
        with self.db.transaction() as conn:
            conn.execute(
                "UPDATE idea_battle_runs SET status='FAILED',error_text=?,completed_at=? WHERE id=? AND status='RUNNING'",
                (str(error_text)[:8000], _now(), run_id),
            )
        return self.get_battle(run_id)

    def get_battle(self, run_id: str) -> dict | None:
        with self.db.read() as conn:
            row = conn.execute("SELECT * FROM idea_battle_runs WHERE id=?", (run_id,)).fetchone()
            return _decode(row)

    def list_battles(self, idea_id: str, *, limit: int = 100) -> list[dict]:
        with self.db.read() as conn:
            rows = conn.execute(
                "SELECT * FROM idea_battle_runs WHERE idea_id=? ORDER BY created_at DESC,id DESC LIMIT ?",
                (idea_id, max(1, min(int(limit), 500))),
            ).fetchall()
            return [_decode(row) for row in rows]

    def record_human_decision(self, *, idea_id: str, version_no: int,
                              decision: str, reviewer: str, reason: str = "",
                              battle_run_id: str | None = None) -> dict:
        decision = str(decision).upper()
        if decision not in {"APPROVE", "REVISE", "REJECT"}:
            raise ValueError("decision 只能是 APPROVE、REVISE 或 REJECT")
        reviewer = str(reviewer or "").strip()
        if not reviewer:
            raise ValueError("审核人不能为空")
        stamp, decision_id = _now(), _id()
        with self.db.transaction() as conn:
            idea = conn.execute(
                "SELECT project_id,current_version_no FROM research_ideas WHERE id=? AND archived_at IS NULL",
                (idea_id,),
            ).fetchone()
            if idea is None:
                raise KeyError(idea_id)
            version = conn.execute(
                "SELECT id FROM idea_versions WHERE idea_id=? AND version_no=?",
                (idea_id, int(version_no)),
            ).fetchone()
            if version is None:
                raise KeyError(f"Idea V{version_no} 不存在")
            if int(idea["current_version_no"]) != int(version_no):
                raise ValueError("只能对当前 Idea 版本作出人工决策，请先加载最新版本")
            battle = None
            if battle_run_id:
                battle = conn.execute(
                    "SELECT * FROM idea_battle_runs WHERE id=? AND idea_id=? AND idea_version_id=? AND status='COMPLETED'",
                    (battle_run_id, idea_id, version["id"]),
                ).fetchone()
                if battle is None:
                    raise ValueError("指定 BATTLE 不存在、未完成或不属于当前版本")
            elif decision == "APPROVE":
                raise ValueError("人工批准前必须完成当前版本的 BATTLE")
            if decision == "APPROVE" and battle is not None:
                judge = _load(battle["judge_json"], {})
                risky = (
                    judge.get("verdict") != "PROMISING"
                    or not judge.get("citation_integrity", {}).get("valid", False)
                )
                if risky and len(reason.strip()) < 10:
                    raise ValueError("BATTLE 裁决非 PROMISING 或引用完整性异常；人工覆盖批准必须填写至少 10 个字符的理由")
            conn.execute(
                "INSERT INTO idea_human_decisions(id,project_id,idea_id,idea_version_id,battle_run_id,decision,reviewer,reason,created_at) "
                "VALUES(?,?,?,?,?,?,?,?,?)",
                (decision_id, idea["project_id"], idea_id, version["id"], battle_run_id,
                 decision, reviewer, reason.strip(), stamp),
            )
            new_status = {"APPROVE": "HUMAN_APPROVED", "REVISE": "NEEDS_REVISION", "REJECT": "REJECTED"}[decision]
            conn.execute(
                "UPDATE research_ideas SET status=?,updated_at=? WHERE id=?",
                (new_status, stamp, idea_id),
            )
            conn.execute(
                "INSERT INTO events(id,project_id,event_type,entity_type,entity_id,payload_json,created_at) "
                "VALUES(?,?,?,?,?,?,?)",
                (_id(), idea["project_id"], "IDEA_HUMAN_DECISION", "research_idea", idea_id,
                 _dump({"decision": decision, "reviewer": reviewer, "battle_run_id": battle_run_id,
                        "version_no": version_no, "reason": reason}), stamp),
            )
        with self.db.read() as conn:
            row = conn.execute("SELECT * FROM idea_human_decisions WHERE id=?", (decision_id,)).fetchone()
            return dict(row)

    def list_decisions(self, idea_id: str) -> list[dict]:
        with self.db.read() as conn:
            rows = conn.execute(
                "SELECT * FROM idea_human_decisions WHERE idea_id=? ORDER BY created_at DESC,id DESC",
                (idea_id,),
            ).fetchall()
            return [dict(row) for row in rows]
