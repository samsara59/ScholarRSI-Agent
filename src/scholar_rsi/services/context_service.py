"""Build and recover bounded project/session context snapshots."""

from __future__ import annotations

from datetime import datetime, timezone

from scholar_rsi.storage.repositories import dumps


class ContextService:
    def __init__(self, projects, sessions, memories, artifacts, events, snapshots):
        self.projects = projects
        self.sessions = sessions
        self.memories = memories
        self.artifacts = artifacts
        self.events = events
        self.snapshots = snapshots

    def build_context(self, project_id: str | None, session_id: str | None,
                      memory_limit: int = 40, artifact_limit: int = 30,
                      event_limit: int = 50) -> dict:
        project = self.projects.get(project_id) if project_id else None
        session = self.sessions.get(session_id) if session_id else None
        project_memories = self.memories.list(
            scope="PROJECT", project_id=project_id, limit=memory_limit
        ) if project_id else []
        global_memories = self.memories.list(scope="GLOBAL", limit=min(20, memory_limit))
        session_memories = self.memories.list(
            scope="SESSION", session_id=session_id, limit=memory_limit
        ) if session_id else []
        # Snapshots are recovery indexes, not copies of the source-of-truth
        # artifact payloads. Keep them bounded; full records remain in SQLite.
        def compact_memory(item):
            result = dict(item)
            if len(result.get("content", "")) > 4000:
                result["content"] = result["content"][:4000] + "…[truncated; full text remains in memory_items]"
            return result
        project_memories = [compact_memory(x) for x in project_memories]
        global_memories = [compact_memory(x) for x in global_memories]
        session_memories = [compact_memory(x) for x in session_memories]
        artifacts = self.artifacts.list(project_id=project_id, limit=artifact_limit)
        compact_artifacts = []
        for artifact in artifacts:
            payload = artifact.get("payload", {})
            payload_text = dumps(payload)
            compact_artifacts.append({
                "id": artifact["id"], "artifact_type": artifact["artifact_type"],
                "title": artifact["title"], "status": artifact["status"],
                "version_no": artifact["version_no"], "created_at": artifact["created_at"],
                "payload_excerpt": payload_text[:5000],
                "payload_truncated": len(payload_text) > 5000,
            })
        events = self.events.list(project_id=project_id, limit=event_limit)
        return {
            "schema": "scholar_rsi.context.v1",
            "created_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
            "project": project,
            "session": session,
            "memory": {
                "session": session_memories,
                "project": project_memories,
                "global": global_memories,
            },
            "recent_artifacts": compact_artifacts,
            "recent_events": events,
        }

    def save_snapshot(self, project_id: str | None, session_id: str | None,
                      snapshot_type: str = "SESSION_RECOVERY") -> dict:
        context = self.build_context(project_id, session_id)
        return self.snapshots.create(
            context, project_id=project_id, session_id=session_id,
            snapshot_type=snapshot_type,
        )

    def recover_latest(self, project_id: str | None = None,
                       session_id: str | None = None) -> dict | None:
        snapshot = self.snapshots.latest(project_id=project_id, session_id=session_id)
        if not snapshot:
            return None
        import hashlib
        actual = hashlib.sha256(dumps(snapshot["content"]).encode("utf-8")).hexdigest()
        if actual != snapshot["checksum"]:
            raise ValueError("上下文快照校验失败：SHA256 不匹配")
        return snapshot
