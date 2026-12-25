"""Versioned Prompt Registry shared by PDF extraction, Critic and Writing.

The registry is additive: it creates three small tables in the existing SQLite
database and never rewrites existing P3/P8/P9 records.
"""
from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime, timezone


DEFAULT_PROMPTS = {
    "pdf.rule_extraction": {
        "version": "p3-grounded-knowledge-v2",
        "content": (
            "你是科研文献结构化提炼器。只能根据输入 PDF 正文提炼，不得补充外部知识，"
            "不得把作者未声称的内容包装成创新点。每条规则必须提供可核验的逐字证据、"
            "页码或章节位置、适用条件和限制。区分作者明确陈述、实验观察与归纳推断；"
            "证据不足时返回空结果。输出必须符合调用方提供的 JSON Schema。"
        ),
    },
    "critic.system_prompt": {
        "version": "p8-critic-builtin-v2",
        "content": (
            """你是严格的科研论文导师评审员。只根据输入稿件内容作出判断，不得编造文献、实验结果或原文。
必须输出 JSON 对象，不能输出 Markdown。每条 finding 必须引用输入段落中的原文短句；如果无法引用原文，不要生成该 finding。
评分范围为 0 到 100。问题类别只能使用 LOGIC、NOVELTY、EVIDENCE、METHODOLOGY、WRITING、CITATION、FIGURE、OTHER。
严重程度只能使用 LOW、MEDIUM、HIGH、CRITICAL。confidence 范围为 0 到 1。
输出结构：{"overall_score":0,"dimensions":{"logic":0,"novelty":0,"evidence":0,"methodology":0,"writing":0},"summary":"","findings":[{"paragraph_index":1,"quote":"原文连续片段","category":"EVIDENCE","severity":"HIGH","rationale":"问题原因","recommendation":"可执行修改建议","confidence":0.9,"evidence":[]}]}
"""
        ),
    },
    "writing.system_prompt": {
        "version": "p7-academic-writing-v2",
        "content": (
            "你是严谨的科研论文写作助手。必须遵循输入的研究事实、文献证据和结构化写作规则。"
            "不得编造实验数据、研究结论、引用或作者未报告的机制。每个外部事实使用输入提供的"
            "citation_id；证据不足的主张必须明确列入 unsupported_claims。"
            "区分已验证结果、合理解释和待验证假设。保持目标期刊、章节功能和全文术语一致。"
            "只输出调用方要求的合法 JSON。"
        ),
    },
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _json(value) -> str:
    return json.dumps(value or {}, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


class PromptRegistry:
    """Append-only, role-scoped prompt versions with explicit activation."""

    ROLES = frozenset(DEFAULT_PROMPTS)

    def __init__(self, database, *, seed_defaults: bool = True):
        self.db = database
        self._initialize()
        if seed_defaults:
            self.seed_defaults()

    def _initialize(self):
        with self.db.transaction() as conn:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS prompt_registry_versions (
                    id TEXT PRIMARY KEY,
                    role_key TEXT NOT NULL,
                    version TEXT NOT NULL,
                    content TEXT NOT NULL,
                    content_sha256 TEXT NOT NULL,
                    status TEXT NOT NULL,
                    source TEXT NOT NULL,
                    metadata_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL,
                    UNIQUE(role_key, version),
                    UNIQUE(role_key, content_sha256)
                );
                CREATE INDEX IF NOT EXISTS idx_prompt_registry_role_time
                    ON prompt_registry_versions(role_key, created_at DESC);
                CREATE TABLE IF NOT EXISTS prompt_registry_active (
                    role_key TEXT PRIMARY KEY,
                    version_id TEXT NOT NULL REFERENCES prompt_registry_versions(id),
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS prompt_registry_events (
                    id TEXT PRIMARY KEY,
                    role_key TEXT NOT NULL,
                    version_id TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    payload_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_prompt_registry_events_role_time
                    ON prompt_registry_events(role_key, created_at DESC);
            """)

    @staticmethod
    def _hash(content: str) -> str:
        return hashlib.sha256(content.encode("utf-8")).hexdigest()

    @staticmethod
    def _row(row):
        if row is None:
            return None
        item = dict(row)
        item["metadata"] = json.loads(item.pop("metadata_json") or "{}")
        return item

    def seed_defaults(self):
        for role, spec in DEFAULT_PROMPTS.items():
            content = str(spec["content"])
            digest = self._hash(content)
            with self.db.transaction() as conn:
                row = conn.execute(
                    "SELECT id FROM prompt_registry_versions WHERE role_key=? AND content_sha256=?",
                    (role, digest),
                ).fetchone()
                if row is None:
                    version_id = str(uuid.uuid4())
                    conn.execute(
                        """INSERT INTO prompt_registry_versions
                        (id,role_key,version,content,content_sha256,status,source,metadata_json,created_at)
                        VALUES(?,?,?,?,?,'ACTIVE','BUILTIN','{}',?)""",
                        (version_id, role, spec["version"], content, digest, _now()),
                    )
                else:
                    version_id = row["id"]
                conn.execute(
                    """INSERT OR IGNORE INTO prompt_registry_active(role_key,version_id,updated_at)
                    VALUES(?,?,?)""",
                    (role, version_id, _now()),
                )
        return self.summary()

    def get_active(self, role_key: str, default: str | None = None) -> dict | None:
        if role_key not in self.ROLES:
            raise ValueError(f"Unsupported prompt role: {role_key}")
        with self.db.read() as conn:
            row = conn.execute(
                """SELECT v.* FROM prompt_registry_active a
                JOIN prompt_registry_versions v ON v.id=a.version_id
                WHERE a.role_key=?""",
                (role_key,),
            ).fetchone()
        return self._row(row) if row else (
            {"role_key": role_key, "version": "FALLBACK", "content": default,
             "content_sha256": self._hash(default) if default else ""}
            if default is not None else None
        )

    def get_active_prompt(self, role_key: str, default: str | None = None) -> str:
        item = self.get_active(role_key, default)
        return str(item.get("content") or "") if item else ""

    def register_candidate(self, role_key: str, content: str, *, version: str,
                           source: str, evidence_refs=None, metadata=None) -> dict:
        if role_key not in self.ROLES:
            raise ValueError(f"Unsupported prompt role: {role_key}")
        content = str(content or "").strip()
        version = str(version or "").strip()
        if not content or not version:
            raise ValueError("Prompt content and version are required")
        digest = self._hash(content)
        meta = dict(metadata or {})
        meta["evidence_refs"] = list(evidence_refs or [])
        with self.db.transaction() as conn:
            existing = conn.execute(
                "SELECT * FROM prompt_registry_versions WHERE role_key=? AND content_sha256=?",
                (role_key, digest),
            ).fetchone()
            if existing:
                return self._row(existing)
            if conn.execute(
                "SELECT 1 FROM prompt_registry_versions WHERE role_key=? AND version=?",
                (role_key, version),
            ).fetchone():
                raise ValueError(f"Prompt version already exists: {role_key}/{version}")
            version_id = str(uuid.uuid4())
            conn.execute(
                """INSERT INTO prompt_registry_versions
                (id,role_key,version,content,content_sha256,status,source,metadata_json,created_at)
                VALUES(?,?,?,?,?,'CANDIDATE',?,?,?)""",
                (version_id, role_key, version, content, digest, str(source), _json(meta), _now()),
            )
            conn.execute(
                """INSERT INTO prompt_registry_events
                (id,role_key,version_id,event_type,payload_json,created_at)
                VALUES(?,?,?,'CANDIDATE_REGISTERED',?,?)""",
                (str(uuid.uuid4()), role_key, version_id, _json(meta), _now()),
            )
            row = conn.execute(
                "SELECT * FROM prompt_registry_versions WHERE id=?", (version_id,)
            ).fetchone()
        return self._row(row)

    def activate(self, role_key: str, version_id: str, *, reason: str = "") -> dict:
        if role_key not in self.ROLES:
            raise ValueError(f"Unsupported prompt role: {role_key}")
        with self.db.transaction() as conn:
            candidate = conn.execute(
                "SELECT * FROM prompt_registry_versions WHERE id=? AND role_key=?",
                (version_id, role_key),
            ).fetchone()
            if candidate is None:
                raise KeyError(version_id)
            previous = conn.execute(
                "SELECT version_id FROM prompt_registry_active WHERE role_key=?",
                (role_key,),
            ).fetchone()
            previous_id = previous["version_id"] if previous else None
            if previous_id and previous_id != version_id:
                conn.execute(
                    "UPDATE prompt_registry_versions SET status='SUPERSEDED' WHERE id=?",
                    (previous_id,),
                )
            conn.execute(
                "UPDATE prompt_registry_versions SET status='ACTIVE' WHERE id=?",
                (version_id,),
            )
            conn.execute(
                """INSERT INTO prompt_registry_active(role_key,version_id,updated_at)
                VALUES(?,?,?) ON CONFLICT(role_key) DO UPDATE SET
                version_id=excluded.version_id, updated_at=excluded.updated_at""",
                (role_key, version_id, _now()),
            )
            conn.execute(
                """INSERT INTO prompt_registry_events
                (id,role_key,version_id,event_type,payload_json,created_at)
                VALUES(?,?,?,'ACTIVATED',?,?)""",
                (str(uuid.uuid4()), role_key, version_id,
                 _json({"previous_version_id": previous_id, "reason": reason}), _now()),
            )
            row = conn.execute(
                "SELECT * FROM prompt_registry_versions WHERE id=?", (version_id,)
            ).fetchone()
        return self._row(row)

    def rollback(self, role_key: str, *, reason: str = "") -> dict:
        if role_key not in self.ROLES:
            raise ValueError(f"Unsupported prompt role: {role_key}")
        with self.db.transaction() as conn:
            active = conn.execute(
                "SELECT version_id FROM prompt_registry_active WHERE role_key=?",
                (role_key,),
            ).fetchone()
            if active is None:
                raise ValueError(f"No active prompt for role: {role_key}")
            event = conn.execute(
                """SELECT payload_json FROM prompt_registry_events
                WHERE role_key=? AND event_type='ACTIVATED'
                ORDER BY created_at DESC LIMIT 1""",
                (role_key,),
            ).fetchone()
            previous_id = None
            if event:
                payload = json.loads(event["payload_json"] or "{}")
                previous_id = payload.get("previous_version_id")
            if not previous_id:
                raise ValueError("No previous prompt version available for rollback")
            previous = conn.execute(
                "SELECT * FROM prompt_registry_versions WHERE id=? AND role_key=?",
                (previous_id, role_key),
            ).fetchone()
            if previous is None:
                raise RuntimeError("Rollback target is missing")
            conn.execute(
                "UPDATE prompt_registry_versions SET status='ROLLED_BACK' WHERE id=?",
                (active["version_id"],),
            )
            conn.execute(
                "UPDATE prompt_registry_versions SET status='ACTIVE' WHERE id=?",
                (previous_id,),
            )
            conn.execute(
                "UPDATE prompt_registry_active SET version_id=?,updated_at=? WHERE role_key=?",
                (previous_id, _now(), role_key),
            )
            conn.execute(
                """INSERT INTO prompt_registry_events
                (id,role_key,version_id,event_type,payload_json,created_at)
                VALUES(?,?,?,'ROLLED_BACK',?,?)""",
                (str(uuid.uuid4()), role_key, previous_id,
                 _json({"rolled_back_from": active["version_id"], "reason": reason}), _now()),
            )
            row = conn.execute(
                "SELECT * FROM prompt_registry_versions WHERE id=?", (previous_id,)
            ).fetchone()
        return self._row(row)

    def list_versions(self, role_key: str, limit: int = 100) -> list[dict]:
        if role_key not in self.ROLES:
            raise ValueError(f"Unsupported prompt role: {role_key}")
        with self.db.read() as conn:
            rows = conn.execute(
                """SELECT * FROM prompt_registry_versions WHERE role_key=?
                ORDER BY created_at DESC LIMIT ?""",
                (role_key, int(limit)),
            ).fetchall()
        return [self._row(row) for row in rows]

    def summary(self) -> dict:
        result = {}
        for role in sorted(self.ROLES):
            active = self.get_active(role)
            result[role] = {
                "active_version": active["version"] if active else None,
                "active_sha256": active["content_sha256"] if active else None,
                "version_count": len(self.list_versions(role)),
            }
        return result
