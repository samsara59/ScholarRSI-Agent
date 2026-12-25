"""Repositories for projects, sessions, memories, artifacts and audit events."""

from __future__ import annotations

import json
import re
import sqlite3
import uuid
from datetime import datetime, timezone
from typing import Any

from .database import Database


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def new_id() -> str:
    return uuid.uuid4().hex


def dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def loads(value: str, default):
    try:
        return json.loads(value)
    except (TypeError, json.JSONDecodeError):
        return default


def rowdict(row):
    return dict(row) if row is not None else None


class ProjectRepository:
    def __init__(self, db: Database):
        self.db = db

    @staticmethod
    def _slug(name: str) -> str:
        base = re.sub(r"[^a-zA-Z0-9\u4e00-\u9fff]+", "-", name.strip()).strip("-").lower()
        return (base or "project")[:48]

    def create(self, name: str, description: str = "") -> dict:
        name = name.strip()
        if not name:
            raise ValueError("项目名称不能为空")
        project_id = new_id()
        stamp = now_iso()
        slug = f"{self._slug(name)}-{project_id[:8]}"
        with self.db.transaction() as conn:
            conn.execute(
                "INSERT INTO projects(id,name,slug,description,status,created_at,updated_at) "
                "VALUES(?,?,?,?,?,?,?)",
                (project_id, name, slug, description.strip(), "ACTIVE", stamp, stamp),
            )
            conn.execute(
                "INSERT INTO events(id,project_id,event_type,entity_type,entity_id,payload_json,created_at) "
                "VALUES(?,?,?,?,?,?,?)",
                (new_id(), project_id, "PROJECT_CREATED", "project", project_id,
                 dumps({"name": name}), stamp),
            )
        return self.get(project_id)

    def get(self, project_id: str) -> dict | None:
        with self.db.read() as conn:
            return rowdict(conn.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone())

    def list(self, include_archived: bool = False) -> list[dict]:
        sql = "SELECT * FROM projects"
        if not include_archived:
            sql += " WHERE archived_at IS NULL AND status='ACTIVE'"
        sql += " ORDER BY updated_at DESC, name COLLATE NOCASE, id"
        with self.db.read() as conn:
            return [dict(r) for r in conn.execute(sql)]

    def rename(self, project_id: str, name: str, description: str | None = None) -> dict:
        if not name.strip():
            raise ValueError("项目名称不能为空")
        stamp = now_iso()
        with self.db.transaction() as conn:
            if description is None:
                conn.execute("UPDATE projects SET name=?,updated_at=? WHERE id=?", (name.strip(), stamp, project_id))
            else:
                conn.execute("UPDATE projects SET name=?,description=?,updated_at=? WHERE id=?",
                             (name.strip(), description.strip(), stamp, project_id))
            if conn.total_changes == 0:
                raise KeyError(project_id)
        return self.get(project_id)

    def archive(self, project_id: str) -> None:
        stamp = now_iso()
        with self.db.transaction() as conn:
            cur = conn.execute(
                "UPDATE projects SET status='ARCHIVED',archived_at=?,updated_at=? WHERE id=? AND archived_at IS NULL",
                (stamp, stamp, project_id),
            )
            if cur.rowcount != 1:
                raise KeyError(project_id)
            conn.execute(
                "INSERT INTO events(id,project_id,event_type,entity_type,entity_id,payload_json,created_at) "
                "VALUES(?,?,?,?,?,?,?)",
                (new_id(), project_id, "PROJECT_ARCHIVED", "project", project_id, "{}", stamp),
            )


class SessionRepository:
    def __init__(self, db: Database):
        self.db = db

    def start(self, project_id: str | None, title: str = "") -> dict:
        session_id, stamp = new_id(), now_iso()
        with self.db.transaction() as conn:
            conn.execute(
                "INSERT INTO sessions(id,project_id,title,status,started_at,last_seen_at) VALUES(?,?,?,?,?,?)",
                (session_id, project_id, title, "ACTIVE", stamp, stamp),
            )
            conn.execute(
                "INSERT INTO events(id,project_id,session_id,event_type,entity_type,entity_id,payload_json,created_at) "
                "VALUES(?,?,?,?,?,?,?,?)",
                (new_id(), project_id, session_id, "SESSION_STARTED", "session", session_id, "{}", stamp),
            )
        return self.get(session_id)

    def get(self, session_id: str) -> dict | None:
        with self.db.read() as conn:
            return rowdict(conn.execute("SELECT * FROM sessions WHERE id=?", (session_id,)).fetchone())

    def latest_active(self, project_id: str | None) -> dict | None:
        with self.db.read() as conn:
            if project_id is None:
                row = conn.execute(
                    "SELECT * FROM sessions WHERE project_id IS NULL AND status='ACTIVE' ORDER BY last_seen_at DESC LIMIT 1"
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT * FROM sessions WHERE project_id=? AND status='ACTIVE' ORDER BY last_seen_at DESC LIMIT 1",
                    (project_id,),
                ).fetchone()
            return rowdict(row)

    def touch(self, session_id: str) -> None:
        with self.db.transaction() as conn:
            conn.execute("UPDATE sessions SET last_seen_at=? WHERE id=? AND status='ACTIVE'", (now_iso(), session_id))

    def close(self, session_id: str, snapshot_id: str | None = None, status: str = "CLOSED") -> None:
        stamp = now_iso()
        with self.db.transaction() as conn:
            row = conn.execute("SELECT project_id FROM sessions WHERE id=?", (session_id,)).fetchone()
            if row is None:
                return
            conn.execute(
                "UPDATE sessions SET status=?,ended_at=?,last_seen_at=?,recovery_snapshot_id=? WHERE id=?",
                (status, stamp, stamp, snapshot_id, session_id),
            )
            conn.execute(
                "INSERT INTO events(id,project_id,session_id,event_type,entity_type,entity_id,payload_json,created_at) "
                "VALUES(?,?,?,?,?,?,?,?)",
                (new_id(), row["project_id"], session_id, "SESSION_CLOSED", "session", session_id,
                 dumps({"status": status, "snapshot_id": snapshot_id}), stamp),
            )

    def list_recent(self, project_id: str | None = None, limit: int = 30) -> list[dict]:
        with self.db.read() as conn:
            if project_id is None:
                rows = conn.execute("SELECT * FROM sessions ORDER BY started_at DESC LIMIT ?", (limit,))
            else:
                rows = conn.execute("SELECT * FROM sessions WHERE project_id=? ORDER BY started_at DESC LIMIT ?",
                                    (project_id, limit))
            return [dict(r) for r in rows]


class MemoryRepository:
    VALID_SCOPES = {"SESSION", "PROJECT", "GLOBAL"}

    def __init__(self, db: Database):
        self.db = db

    def create(self, *, scope: str, title: str, content: str, category: str = "NOTE",
               project_id: str | None = None, session_id: str | None = None,
               source_type: str = "USER", source_ref: str = "", importance: int = 3,
               confidence: float = 1.0, tags: list[str] | None = None,
               metadata: dict | None = None) -> dict:
        scope = scope.upper()
        if scope not in self.VALID_SCOPES:
            raise ValueError(f"无效记忆范围：{scope}")
        if not title.strip() or not content.strip():
            raise ValueError("记忆标题和内容不能为空")
        if scope == "SESSION" and not session_id:
            raise ValueError("SESSION 记忆必须关联 session_id")
        if scope == "PROJECT" and not project_id:
            raise ValueError("PROJECT 记忆必须关联 project_id")
        if not 1 <= int(importance) <= 5:
            raise ValueError("importance 必须在 1–5 之间")
        if not 0 <= float(confidence) <= 1:
            raise ValueError("confidence 必须在 0–1 之间")
        memory_id, stamp = new_id(), now_iso()
        with self.db.transaction() as conn:
            conn.execute(
                "INSERT INTO memory_items(id,scope,project_id,session_id,category,title,content,source_type,source_ref,"
                "importance,confidence,tags_json,metadata_json,created_at,updated_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (memory_id, scope, project_id, session_id, category, title.strip(), content.strip(),
                 source_type, source_ref, int(importance), float(confidence), dumps(tags or []),
                 dumps(metadata or {}), stamp, stamp),
            )
            conn.execute(
                "INSERT INTO events(id,project_id,session_id,event_type,entity_type,entity_id,payload_json,created_at) "
                "VALUES(?,?,?,?,?,?,?,?)",
                (new_id(), project_id, session_id, "MEMORY_CREATED", "memory", memory_id,
                 dumps({"scope": scope, "category": category, "title": title.strip()}), stamp),
            )
        return self.get(memory_id)

    def get(self, memory_id: str) -> dict | None:
        with self.db.read() as conn:
            row = conn.execute("SELECT * FROM memory_items WHERE id=?", (memory_id,)).fetchone()
            return self._decode(row) if row else None

    @staticmethod
    def _decode(row) -> dict:
        item = dict(row)
        item["tags"] = loads(item.pop("tags_json"), [])
        item["metadata"] = loads(item.pop("metadata_json"), {})
        return item

    def list(self, *, scope: str | None = None, project_id: str | None = None,
             session_id: str | None = None, include_archived: bool = False,
             limit: int = 200) -> list[dict]:
        clauses, params = [], []
        if not include_archived:
            clauses.append("archived_at IS NULL")
        if scope:
            clauses.append("scope=?"); params.append(scope.upper())
        if project_id is not None:
            clauses.append("project_id=?"); params.append(project_id)
        if session_id is not None:
            clauses.append("session_id=?"); params.append(session_id)
        sql = "SELECT * FROM memory_items"
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY importance DESC, updated_at DESC, id LIMIT ?"
        params.append(max(1, min(int(limit), 2000)))
        with self.db.read() as conn:
            return [self._decode(r) for r in conn.execute(sql, params)]

    def update(self, memory_id: str, *, title: str, content: str, category: str,
               importance: int = 3, tags: list[str] | None = None) -> dict:
        stamp = now_iso()
        with self.db.transaction() as conn:
            cur = conn.execute(
                "UPDATE memory_items SET title=?,content=?,category=?,importance=?,tags_json=?,updated_at=? "
                "WHERE id=? AND archived_at IS NULL",
                (title.strip(), content.strip(), category, int(importance), dumps(tags or []), stamp, memory_id),
            )
            if cur.rowcount != 1:
                raise KeyError(memory_id)
            row = conn.execute("SELECT project_id,session_id FROM memory_items WHERE id=?", (memory_id,)).fetchone()
            conn.execute(
                "INSERT INTO events(id,project_id,session_id,event_type,entity_type,entity_id,payload_json,created_at) "
                "VALUES(?,?,?,?,?,?,?,?)",
                (new_id(), row["project_id"], row["session_id"], "MEMORY_UPDATED", "memory", memory_id,
                 dumps({"title": title.strip()}), stamp),
            )
        return self.get(memory_id)

    def archive(self, memory_id: str) -> None:
        stamp = now_iso()
        with self.db.transaction() as conn:
            cur = conn.execute("UPDATE memory_items SET archived_at=?,updated_at=? WHERE id=? AND archived_at IS NULL",
                               (stamp, stamp, memory_id))
            if cur.rowcount != 1:
                raise KeyError(memory_id)
            row = conn.execute("SELECT project_id,session_id FROM memory_items WHERE id=?", (memory_id,)).fetchone()
            conn.execute(
                "INSERT INTO events(id,project_id,session_id,event_type,entity_type,entity_id,payload_json,created_at) "
                "VALUES(?,?,?,?,?,?,?,?)",
                (new_id(), row["project_id"], row["session_id"], "MEMORY_ARCHIVED", "memory", memory_id, "{}", stamp),
            )

    def search(self, query: str, *, project_id: str | None = None, session_id: str | None = None, limit: int = 20) -> list[dict]:
        query = query.strip()
        if not query:
            return []
        limit = max(1, min(int(limit), 100))
        with self.db.read() as conn:
            results = []
            try:
                # Quote each token to avoid FTS operator injection and syntax errors.
                tokens = [t.replace('"', '""') for t in re.findall(r"[\w\u4e00-\u9fff]+", query)]
                if tokens:
                    match = " AND ".join(f'"{t}"' for t in tokens)
                    if project_id or session_id:
                        rows = conn.execute(
                            "SELECT m.* FROM memory_fts f JOIN memory_items m ON m.id=f.memory_id "
                            "WHERE memory_fts MATCH ? AND m.archived_at IS NULL "
                            "AND ((? IS NOT NULL AND m.project_id=?) OR m.scope='GLOBAL' "
                            "OR (? IS NOT NULL AND m.scope='SESSION' AND m.session_id=?)) "
                            "ORDER BY rank LIMIT ?",
                            (match, project_id, project_id, session_id, session_id, limit)
                        )
                    else:
                        rows = conn.execute(
                            "SELECT m.* FROM memory_fts f JOIN memory_items m ON m.id=f.memory_id "
                            "WHERE memory_fts MATCH ? AND m.archived_at IS NULL ORDER BY rank LIMIT ?",
                            (match, limit)
                        )
                    results = [self._decode(r) for r in rows]
            except sqlite3.OperationalError:
                # FTS5 is optional; use parameterized LIKE fallback below.
                results = []
            if results:
                return results
            like = f"%{query}%"
            sql = "SELECT * FROM memory_items WHERE archived_at IS NULL AND (title LIKE ? OR content LIKE ?)"
            params: list = [like, like]
            if project_id or session_id:
                sql += " AND ((? IS NOT NULL AND project_id=?) OR scope='GLOBAL' OR (? IS NOT NULL AND scope='SESSION' AND session_id=?))"
                params.extend([project_id, project_id, session_id, session_id])
            sql += " ORDER BY importance DESC, updated_at DESC, id LIMIT ?"; params.append(limit)
            return [self._decode(r) for r in conn.execute(sql, params)]


class ArtifactRepository:
    def __init__(self, db: Database):
        self.db = db

    def create(self, *, artifact_type: str, title: str, payload: dict,
               project_id: str | None = None, file_path: str = "", sha256: str = "",
               status: str = "ACTIVE", append_version: bool = False) -> dict:
        if not artifact_type.strip() or not title.strip():
            raise ValueError("artifact_type 和 title 不能为空")
        artifact_id, stamp = new_id(), now_iso()
        with self.db.transaction() as conn:
            version_no, supersedes_id = 1, None
            if append_version:
                if project_id is None:
                    row = conn.execute(
                        "SELECT id,version_no FROM artifacts WHERE project_id IS NULL AND artifact_type=? AND title=? "
                        "AND archived_at IS NULL ORDER BY version_no DESC LIMIT 1",
                        (artifact_type, title),
                    ).fetchone()
                else:
                    row = conn.execute(
                        "SELECT id,version_no FROM artifacts WHERE project_id=? AND artifact_type=? AND title=? "
                        "AND archived_at IS NULL ORDER BY version_no DESC LIMIT 1",
                        (project_id, artifact_type, title),
                    ).fetchone()
                if row:
                    version_no, supersedes_id = int(row["version_no"]) + 1, row["id"]
            conn.execute(
                "INSERT INTO artifacts(id,project_id,artifact_type,title,payload_json,file_path,sha256,status,version_no,"
                "supersedes_id,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                (artifact_id, project_id, artifact_type, title, dumps(payload), file_path, sha256,
                 status, version_no, supersedes_id, stamp, stamp),
            )
            conn.execute(
                "INSERT INTO events(id,project_id,event_type,entity_type,entity_id,payload_json,created_at) "
                "VALUES(?,?,?,?,?,?,?)",
                (new_id(), project_id, "ARTIFACT_CREATED", "artifact", artifact_id,
                 dumps({"artifact_type": artifact_type, "title": title, "version_no": version_no}), stamp),
            )
        return self.get(artifact_id)

    def get(self, artifact_id: str) -> dict | None:
        with self.db.read() as conn:
            row = conn.execute("SELECT * FROM artifacts WHERE id=?", (artifact_id,)).fetchone()
            return self._decode(row) if row else None

    @staticmethod
    def _decode(row) -> dict:
        item = dict(row)
        item["payload"] = loads(item.pop("payload_json"), {})
        return item

    def list(self, *, project_id: str | None = None, artifact_type: str | None = None,
             include_archived: bool = False, limit: int = 500) -> list[dict]:
        clauses, params = [], []
        clauses.append("project_id IS NULL" if project_id is None else "project_id=?")
        if project_id is not None:
            params.append(project_id)
        if artifact_type:
            clauses.append("artifact_type=?"); params.append(artifact_type)
        if not include_archived:
            clauses.append("archived_at IS NULL")
        sql = "SELECT * FROM artifacts WHERE " + " AND ".join(clauses)
        sql += " ORDER BY created_at DESC, version_no DESC, id DESC LIMIT ?"; params.append(max(1, min(int(limit), 5000)))
        with self.db.read() as conn:
            return [self._decode(r) for r in conn.execute(sql, params)]

    def update(self, artifact_id: str, *, payload: dict | None = None, status: str | None = None) -> dict:
        stamp = now_iso()
        with self.db.transaction() as conn:
            row = conn.execute("SELECT project_id,payload_json,status FROM artifacts WHERE id=? AND archived_at IS NULL",
                               (artifact_id,)).fetchone()
            if row is None:
                raise KeyError(artifact_id)
            new_payload = dumps(payload) if payload is not None else row["payload_json"]
            new_status = status if status is not None else row["status"]
            conn.execute("UPDATE artifacts SET payload_json=?,status=?,updated_at=? WHERE id=?",
                         (new_payload, new_status, stamp, artifact_id))
            conn.execute(
                "INSERT INTO events(id,project_id,event_type,entity_type,entity_id,payload_json,created_at) "
                "VALUES(?,?,?,?,?,?,?)",
                (new_id(), row["project_id"], "ARTIFACT_UPDATED", "artifact", artifact_id,
                 dumps({"status": new_status}), stamp),
            )
        return self.get(artifact_id)

    def archive(self, artifact_id: str) -> None:
        stamp = now_iso()
        with self.db.transaction() as conn:
            row = conn.execute("SELECT project_id FROM artifacts WHERE id=? AND archived_at IS NULL", (artifact_id,)).fetchone()
            if row is None:
                raise KeyError(artifact_id)
            conn.execute("UPDATE artifacts SET archived_at=?,updated_at=? WHERE id=?", (stamp, stamp, artifact_id))
            conn.execute(
                "INSERT INTO events(id,project_id,event_type,entity_type,entity_id,payload_json,created_at) "
                "VALUES(?,?,?,?,?,?,?)",
                (new_id(), row["project_id"], "ARTIFACT_ARCHIVED", "artifact", artifact_id, "{}", stamp),
            )


class EventRepository:
    def __init__(self, db: Database):
        self.db = db

    def append(self, event_type: str, *, project_id: str | None = None,
               session_id: str | None = None, entity_type: str = "", entity_id: str = "",
               payload: dict | None = None) -> str:
        event_id, stamp = new_id(), now_iso()
        with self.db.transaction() as conn:
            conn.execute(
                "INSERT INTO events(id,project_id,session_id,event_type,entity_type,entity_id,payload_json,created_at) "
                "VALUES(?,?,?,?,?,?,?,?)",
                (event_id, project_id, session_id, event_type, entity_type, entity_id, dumps(payload or {}), stamp),
            )
        return event_id

    def list(self, project_id: str | None = None, limit: int = 100) -> list[dict]:
        with self.db.read() as conn:
            if project_id is None:
                rows = conn.execute("SELECT * FROM events WHERE project_id IS NULL ORDER BY created_at DESC, id DESC LIMIT ?", (limit,))
            else:
                rows = conn.execute("SELECT * FROM events WHERE project_id=? ORDER BY created_at DESC, id DESC LIMIT ?", (project_id, limit))
            result = []
            for row in rows:
                item = dict(row); item["payload"] = loads(item.pop("payload_json"), {}); result.append(item)
            return result


class SnapshotRepository:
    def __init__(self, db: Database):
        self.db = db

    def create(self, content: dict, *, project_id: str | None = None,
               session_id: str | None = None, snapshot_type: str = "CONTEXT") -> dict:
        import hashlib
        content_json = dumps(content)
        checksum = hashlib.sha256(content_json.encode("utf-8")).hexdigest()
        snapshot_id, stamp = new_id(), now_iso()
        with self.db.transaction() as conn:
            conn.execute(
                "INSERT INTO snapshots(id,project_id,session_id,snapshot_type,content_json,checksum,created_at) "
                "VALUES(?,?,?,?,?,?,?)",
                (snapshot_id, project_id, session_id, snapshot_type, content_json, checksum, stamp),
            )
        return {"id": snapshot_id, "project_id": project_id, "session_id": session_id,
                "snapshot_type": snapshot_type, "content": content, "checksum": checksum, "created_at": stamp}

    def latest(self, *, project_id: str | None = None, session_id: str | None = None) -> dict | None:
        clauses, params = [], []
        if session_id is not None:
            clauses.append("session_id=?"); params.append(session_id)
            if project_id is not None:
                clauses.append("project_id=?"); params.append(project_id)
        elif project_id is None:
            clauses.append("project_id IS NULL")
        else:
            clauses.append("project_id=?"); params.append(project_id)
        sql = "SELECT * FROM snapshots"
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY created_at DESC, id DESC LIMIT 1"
        with self.db.read() as conn:
            row = conn.execute(sql, params).fetchone()
            if not row:
                return None
            item = dict(row); item["content"] = loads(item.pop("content_json"), {})
            return item


class SettingsRepository:
    def __init__(self, db: Database):
        self.db = db

    def get(self, key: str, default=None):
        with self.db.read() as conn:
            row = conn.execute("SELECT value_json FROM app_settings WHERE key=?", (key,)).fetchone()
            return loads(row[0], default) if row else default

    def set(self, key: str, value) -> None:
        stamp = now_iso()
        with self.db.transaction() as conn:
            conn.execute(
                "INSERT INTO app_settings(key,value_json,updated_at) VALUES(?,?,?) "
                "ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json,updated_at=excluded.updated_at",
                (key, dumps(value), stamp),
            )


class TaskRunRepository:
    """Persistent task state and failure records; does not execute tasks."""
    def __init__(self, db: Database):
        self.db = db

    def create(self, task_type: str, title: str, *, project_id: str | None = None,
               session_id: str | None = None, input_data: dict | None = None,
               status: str = "PENDING") -> dict:
        task_id, stamp = new_id(), now_iso()
        with self.db.transaction() as conn:
            conn.execute(
                "INSERT INTO task_runs(id,project_id,session_id,task_type,title,status,input_json,output_json,error_text,started_at,updated_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (task_id, project_id, session_id, task_type, title, status,
                 dumps(input_data or {}), "{}", "", stamp, stamp),
            )
            conn.execute(
                "INSERT INTO events(id,project_id,session_id,event_type,entity_type,entity_id,payload_json,created_at) "
                "VALUES(?,?,?,?,?,?,?,?)",
                (new_id(), project_id, session_id, "TASK_CREATED", "task_run", task_id,
                 dumps({"task_type": task_type, "status": status}), stamp),
            )
        return self.get(task_id)

    def get(self, task_id: str) -> dict | None:
        with self.db.read() as conn:
            row = conn.execute("SELECT * FROM task_runs WHERE id=?", (task_id,)).fetchone()
            if row is None:
                return None
            item = dict(row)
            item["input"] = loads(item.pop("input_json"), {})
            item["output"] = loads(item.pop("output_json"), {})
            return item

    def update(self, task_id: str, *, status: str, output: dict | None = None,
               error_text: str | None = None, finished: bool = False) -> dict:
        stamp = now_iso()
        with self.db.transaction() as conn:
            row = conn.execute("SELECT project_id,session_id,output_json,error_text FROM task_runs WHERE id=?", (task_id,)).fetchone()
            if row is None:
                raise KeyError(task_id)
            output_json = dumps(output) if output is not None else row["output_json"]
            error = error_text if error_text is not None else row["error_text"]
            conn.execute(
                "UPDATE task_runs SET status=?,output_json=?,error_text=?,updated_at=?,finished_at=? WHERE id=?",
                (status, output_json, error, stamp, stamp if finished else None, task_id),
            )
            conn.execute(
                "INSERT INTO events(id,project_id,session_id,event_type,entity_type,entity_id,payload_json,created_at) "
                "VALUES(?,?,?,?,?,?,?,?)",
                (new_id(), row["project_id"], row["session_id"], "TASK_STATUS_CHANGED", "task_run", task_id,
                 dumps({"status": status, "error": error}), stamp),
            )
        return self.get(task_id)

    def list(self, project_id: str | None = None, limit: int = 100) -> list[dict]:
        with self.db.read() as conn:
            if project_id is None:
                rows = conn.execute("SELECT * FROM task_runs WHERE project_id IS NULL ORDER BY updated_at DESC LIMIT ?", (limit,))
            else:
                rows = conn.execute("SELECT * FROM task_runs WHERE project_id=? ORDER BY updated_at DESC LIMIT ?", (project_id, limit))
            result = []
            for row in rows:
                item = dict(row)
                item["input"] = loads(item.pop("input_json"), {})
                item["output"] = loads(item.pop("output_json"), {})
                result.append(item)
            return result


class MemoryConflictRepository:
    """Stores potential conflicts for human review; never auto-merges memories."""
    def __init__(self, db: Database):
        self.db = db

    def add_candidate(self, memory_a_id: str, memory_b_id: str, reason: str) -> dict:
        if memory_a_id == memory_b_id:
            raise ValueError("冲突候选不能引用同一条记忆")
        a, b = sorted((memory_a_id, memory_b_id))
        conflict_id, stamp = new_id(), now_iso()
        with self.db.transaction() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO memory_conflicts(id,memory_a_id,memory_b_id,reason,status,created_at) "
                "VALUES(?,?,?,?,?,?)",
                (conflict_id, a, b, reason, "PENDING_REVIEW", stamp),
            )
            row = conn.execute("SELECT * FROM memory_conflicts WHERE memory_a_id=? AND memory_b_id=?", (a, b)).fetchone()
            return dict(row)

    def list(self, status: str | None = None, limit: int = 200) -> list[dict]:
        with self.db.read() as conn:
            if status:
                rows = conn.execute("SELECT * FROM memory_conflicts WHERE status=? ORDER BY created_at DESC LIMIT ?", (status, limit))
            else:
                rows = conn.execute("SELECT * FROM memory_conflicts ORDER BY created_at DESC LIMIT ?", (limit,))
            return [dict(r) for r in rows]

    def review(self, conflict_id: str, status: str, resolution: str = "") -> dict:
        if status not in {"CONFIRMED", "REJECTED", "RESOLVED", "PENDING_REVIEW"}:
            raise ValueError("无效冲突审核状态")
        stamp = now_iso()
        with self.db.transaction() as conn:
            cur = conn.execute(
                "UPDATE memory_conflicts SET status=?,resolution=?,reviewed_at=? WHERE id=?",
                (status, resolution, stamp, conflict_id),
            )
            if cur.rowcount != 1:
                raise KeyError(conflict_id)
            row = conn.execute("SELECT * FROM memory_conflicts WHERE id=?", (conflict_id,)).fetchone()
            conn.execute(
                "INSERT INTO events(id,event_type,entity_type,entity_id,payload_json,created_at) VALUES(?,?,?,?,?,?)",
                (new_id(), "MEMORY_CONFLICT_REVIEWED", "memory_conflict", conflict_id,
                 dumps({"status": status, "resolution": resolution}), stamp),
            )
            return dict(row)
