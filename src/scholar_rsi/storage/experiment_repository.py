"""Experiment protocols and links to the original research records."""

from __future__ import annotations

from typing import Any

from .database import Database
from .repositories import dumps, loads, new_id, now_iso


class ExperimentRepository:
    def __init__(self, db: Database):
        self.db = db

    def create_protocol(
        self,
        *,
        project_id: str | None,
        title: str,
        hypothesis: str,
        protocol: dict,
        protocol_hash: str,
        artifact_payload: dict,
    ) -> dict:
        if not title.strip() or not hypothesis.strip():
            raise ValueError("实验名称和研究假设不能为空")
        protocol_id, artifact_id, stamp = new_id(), new_id(), now_iso()
        with self.db.transaction() as conn:
            conn.execute(
                "INSERT INTO artifacts(id,project_id,artifact_type,title,payload_json,file_path,sha256,status,"
                "version_no,supersedes_id,created_at,updated_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    artifact_id, project_id, "experiment_plan", title.strip(),
                    dumps(artifact_payload), "", "", "PLANNED_NOT_EXECUTED",
                    1, None, stamp, stamp,
                ),
            )
            conn.execute(
                "INSERT INTO experiment_protocols(id,project_id,artifact_id,title,hypothesis,protocol_json,"
                "protocol_hash,status,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (
                    protocol_id, project_id, artifact_id, title.strip(),
                    hypothesis.strip(), dumps(protocol), protocol_hash,
                    "ACTIVE", stamp, stamp,
                ),
            )
            conn.execute(
                "INSERT INTO events(id,project_id,event_type,entity_type,entity_id,payload_json,created_at) "
                "VALUES(?,?,?,?,?,?,?)",
                (
                    new_id(), project_id, "ARTIFACT_CREATED", "artifact", artifact_id,
                    dumps({"artifact_type": "experiment_plan", "title": title.strip()}), stamp,
                ),
            )
            conn.execute(
                "INSERT INTO events(id,project_id,event_type,entity_type,entity_id,payload_json,created_at) "
                "VALUES(?,?,?,?,?,?,?)",
                (
                    new_id(), project_id, "EXPERIMENT_PROTOCOL_CREATED", "experiment_protocol", protocol_id,
                    dumps({"title": title.strip(), "protocol_hash": protocol_hash}), stamp,
                ),
            )
        return self.get_protocol(protocol_id)

    def register_legacy_protocol(
        self,
        *,
        artifact_id: str,
        project_id: str | None,
        title: str,
        hypothesis: str,
        protocol: dict,
        protocol_hash: str,
    ) -> dict | None:
        """Register an existing P1 experiment_plan artifact without rewriting it."""
        with self.db.transaction() as conn:
            exists = conn.execute(
                "SELECT id FROM experiment_protocols WHERE artifact_id=?", (artifact_id,)
            ).fetchone()
            if exists:
                return self.get_protocol(exists["id"])
            protocol_id, stamp = new_id(), now_iso()
            conn.execute(
                "INSERT INTO experiment_protocols(id,project_id,artifact_id,title,hypothesis,protocol_json,"
                "protocol_hash,status,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (
                    protocol_id, project_id, artifact_id, title, hypothesis,
                    dumps(protocol), protocol_hash, "ACTIVE", stamp, stamp,
                ),
            )
            conn.execute(
                "INSERT INTO events(id,project_id,event_type,entity_type,entity_id,payload_json,created_at) "
                "VALUES(?,?,?,?,?,?,?)",
                (
                    new_id(), project_id, "EXPERIMENT_PROTOCOL_MIGRATED", "experiment_protocol", protocol_id,
                    dumps({"legacy_artifact_id": artifact_id}), stamp,
                ),
            )
        return self.get_protocol(protocol_id)

    def get_protocol(self, protocol_id: str) -> dict | None:
        with self.db.read() as conn:
            row = conn.execute(
                "SELECT * FROM experiment_protocols WHERE id=?", (protocol_id,)
            ).fetchone()
        if row is None:
            return None
        item = dict(row)
        item["protocol"] = loads(item.pop("protocol_json"), {})
        return item

    def list_protocols(self, project_id: str | None, limit: int = 500) -> list[dict]:
        sql = "SELECT * FROM experiment_protocols WHERE "
        params: list[Any] = []
        if project_id is None:
            sql += "project_id IS NULL"
        else:
            sql += "project_id=?"
            params.append(project_id)
        sql += " AND status!='ARCHIVED' ORDER BY created_at DESC,id DESC LIMIT ?"
        params.append(max(1, min(int(limit), 2000)))
        with self.db.read() as conn:
            rows = conn.execute(sql, params).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["protocol"] = loads(item.pop("protocol_json"), {})
            result.append(item)
        return result
