"""Persistence for dynamic Evolution Target definitions and relationships."""
from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timezone


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _dump(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _load(value, fallback):
    try:
        parsed = json.loads(value) if value else fallback
        return parsed if isinstance(parsed, type(fallback)) else fallback
    except (TypeError, ValueError):
        return fallback


class EvolutionTargetRepository:
    """Append-audited target registry on the existing core database."""

    def __init__(self, database):
        self.db = database

    @staticmethod
    def _target(row):
        if row is None:
            return None
        item = dict(row)
        item["allowed_strategies"] = _load(item.pop("allowed_strategies_json", "[]"), [])
        item["release_policy"] = _load(item.pop("release_policy_json", "{}"), {})
        item["metadata"] = _load(item.pop("metadata_json", "{}"), {})
        return item

    @staticmethod
    def _track(row):
        item = dict(row)
        item["allowed_strategies"] = _load(item.pop("allowed_strategies_json", "[]"), [])
        item["metadata"] = _load(item.pop("metadata_json", "{}"), {})
        return item

    @staticmethod
    def _binding(row):
        if row is None:
            return None
        item = dict(row)
        item["config"] = _load(item.pop("config_json", "{}"), {})
        return item

    def _event(self, conn, event_type, target_id, payload=None):
        conn.execute(
            """INSERT INTO events(
                id, project_id, session_id, event_type, entity_type,
                entity_id, payload_json, created_at
            ) VALUES(?,NULL,NULL,?,'evolution_target',?,?,?)""",
            (str(uuid.uuid4()), event_type, target_id, _dump(payload or {}), _now()),
        )

    def get_target(self, target_id: str):
        with self.db.read() as conn:
            row = conn.execute(
                "SELECT * FROM evolution_targets WHERE target_id=?", (target_id,)
            ).fetchone()
        return self._target(row)

    def list_targets(self, include_retired: bool = False):
        query = "SELECT * FROM evolution_targets"
        if not include_retired:
            query += " WHERE lifecycle_status <> 'RETIRED'"
        query += " ORDER BY CASE lifecycle_status WHEN 'ACTIVE' THEN 0 WHEN 'PAUSED' THEN 1 ELSE 2 END, display_name COLLATE NOCASE"
        with self.db.read() as conn:
            rows = conn.execute(query).fetchall()
            targets = [self._target(row) for row in rows]
            for target in targets:
                track_rows = conn.execute(
                    "SELECT * FROM evolution_target_tracks WHERE target_id=? ORDER BY track_id",
                    (target["target_id"],),
                ).fetchall()
                binding_rows = conn.execute(
                    "SELECT * FROM evolution_target_bindings WHERE target_id=? ORDER BY binding_type,binding_key",
                    (target["target_id"],),
                ).fetchall()
                dep_rows = conn.execute(
                    "SELECT target_id,depends_on_target_id,dependency_type,impact_policy_json,created_at "
                    "FROM evolution_target_dependencies WHERE target_id=? ORDER BY depends_on_target_id,dependency_type",
                    (target["target_id"],),
                ).fetchall()
                target["tracks"] = [self._track(row) for row in track_rows]
                target["bindings"] = [self._binding(row) for row in binding_rows]
                target["dependencies"] = [
                    {**dict(row), "impact_policy": _load(row["impact_policy_json"], {})}
                    for row in dep_rows
                ]
        return targets

    @staticmethod
    def _target_definition_matches(row, item):
        expected = {
            "target_type": item["target_type"],
            "display_name": item["display_name"],
            "description": item.get("description", ""),
            "owner_module": item.get("owner_module", ""),
            "lifecycle_status": item.get("lifecycle_status", "ACTIVE"),
            "integration_status": item.get("integration_status", "DECLARED"),
            "workspace_key": item.get("workspace_key", ""),
            "benchmark_key": item.get("benchmark_key", ""),
            "evaluator_key": item.get("evaluator_key", ""),
            "allowed_strategies_json": item.get("allowed_strategies", []),
            "release_policy_json": item.get("release_policy", {}),
            "metadata_json": item.get("metadata", {}),
        }
        for key, value in expected.items():
            if key.endswith("_json"):
                if _load(row[key], [] if key == "allowed_strategies_json" else {}) != value:
                    return False
            elif row[key] != value:
                return False
        return True

    def register_target(self, item: dict) -> bool:
        """Create once; exact repeats are idempotent, conflicting definitions fail."""
        stamp = _now()
        with self.db.transaction() as conn:
            existing = conn.execute(
                "SELECT * FROM evolution_targets WHERE target_id=?",
                (item["target_id"],),
            ).fetchone()
            if existing is not None:
                if not self._target_definition_matches(existing, item):
                    raise ValueError(
                        f"目标定义冲突: {item['target_id']}；请使用 update_target 显式修改"
                    )
                return False

            conn.execute(
                """INSERT INTO evolution_targets(
                    target_id,target_type,display_name,description,owner_module,
                    lifecycle_status,integration_status,workspace_key,benchmark_key,
                    evaluator_key,allowed_strategies_json,release_policy_json,
                    metadata_json,created_at,updated_at,retired_at
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    item["target_id"], item["target_type"], item["display_name"],
                    item.get("description", ""), item.get("owner_module", ""),
                    item.get("lifecycle_status", "ACTIVE"),
                    item.get("integration_status", "DECLARED"),
                    item.get("workspace_key", ""), item.get("benchmark_key", ""),
                    item.get("evaluator_key", ""), _dump(item.get("allowed_strategies", [])),
                    _dump(item.get("release_policy", {})), _dump(item.get("metadata", {})),
                    stamp, stamp,
                    stamp if item.get("lifecycle_status", "ACTIVE") == "RETIRED" else None,
                ),
            )
            self._event(conn, "EVOLUTION_TARGET_REGISTERED", item["target_id"], {
                "target_type": item["target_type"],
                "integration_status": item.get("integration_status", "DECLARED"),
            })
        return True

    def update_target(self, target_id: str, changes: dict) -> dict | None:
        allowed = {
            "target_type", "display_name", "description", "owner_module", "lifecycle_status",
            "integration_status", "workspace_key", "benchmark_key", "evaluator_key",
            "allowed_strategies", "release_policy", "metadata",
        }
        values = {key: value for key, value in changes.items() if key in allowed}
        if not values:
            raise ValueError("没有可更新的目标字段")
        json_fields = {"allowed_strategies", "release_policy", "metadata"}
        assignments, params = [], []
        for key, value in values.items():
            column = key + "_json" if key in json_fields else key
            assignments.append(f"{column}=?")
            params.append(_dump(value) if key in json_fields else value)
        assignments.append("updated_at=?")
        params.append(_now())
        if "lifecycle_status" in values:
            assignments.append("retired_at=?")
            params.append(_now() if values["lifecycle_status"] == "RETIRED" else None)
        params.append(target_id)
        with self.db.transaction() as conn:
            cur = conn.execute(
                f"UPDATE evolution_targets SET {', '.join(assignments)} WHERE target_id=?",
                tuple(params),
            )
            if cur.rowcount:
                if values.get("lifecycle_status") == "RETIRED":
                    conn.execute(
                        "UPDATE evolution_target_bindings SET binding_status='DISABLED',updated_at=? WHERE target_id=?",
                        (_now(), target_id),
                    )
                self._event(conn, "EVOLUTION_TARGET_UPDATED", target_id, {"fields": sorted(values)})
        return self.get_target(target_id)

    @staticmethod
    def _target_lifecycle(conn, target_id):
        row = conn.execute(
            "SELECT lifecycle_status FROM evolution_targets WHERE target_id=?",
            (target_id,),
        ).fetchone()
        if row is None:
            raise KeyError(f"目标不存在: {target_id}")
        return str(row["lifecycle_status"])

    @staticmethod
    def _track_definition_matches(row, target_id, item):
        expected = {
            "track_type": item["track_type"],
            "display_name": item["display_name"],
            "integration_status": item.get("integration_status", "DECLARED"),
            "benchmark_key": item.get("benchmark_key", ""),
            "evaluator_key": item.get("evaluator_key", ""),
            "allowed_strategies_json": item.get("allowed_strategies", []),
            "metadata_json": item.get("metadata", {}),
        }
        if row["target_id"] != target_id:
            return False
        for key, value in expected.items():
            if key.endswith("_json"):
                if _load(row[key], [] if key == "allowed_strategies_json" else {}) != value:
                    return False
            elif row[key] != value:
                return False
        return True

    def register_track(self, target_id: str, item: dict) -> bool:
        stamp = _now()
        with self.db.transaction() as conn:
            lifecycle = self._target_lifecycle(conn, target_id)
            if lifecycle == "RETIRED":
                raise ValueError(f"已退役目标不能新增轨道: {target_id}")
            existing = conn.execute(
                "SELECT * FROM evolution_target_tracks WHERE target_id=? AND track_id=?",
                (target_id, item["track_id"]),
            ).fetchone()
            if existing is not None:
                if not self._track_definition_matches(existing, target_id, item):
                    raise ValueError(
                        f"轨道定义冲突: {target_id}/{item['track_id']}；请使用显式更新接口"
                    )
                return False
            conn.execute(
                """INSERT INTO evolution_target_tracks(
                    target_id,track_id,track_type,display_name,integration_status,
                    benchmark_key,evaluator_key,allowed_strategies_json,metadata_json,
                    created_at,updated_at
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    target_id, item["track_id"], item["track_type"], item["display_name"],
                    item.get("integration_status", "DECLARED"), item.get("benchmark_key", ""),
                    item.get("evaluator_key", ""), _dump(item.get("allowed_strategies", [])),
                    _dump(item.get("metadata", {})), stamp, stamp,
                ),
            )
            self._event(conn, "EVOLUTION_TARGET_TRACK_REGISTERED", target_id, {
                "track_id": item["track_id"], "track_type": item["track_type"]
            })
        return True

    def get_target_binding(self, target_id: str, binding_type: str, binding_key: str):
        with self.db.read() as conn:
            row = conn.execute(
                """SELECT target_id,binding_type,binding_key,binding_status,config_json
                   FROM evolution_target_bindings
                   WHERE target_id=? AND binding_type=? AND binding_key=?""",
                (target_id, binding_type, binding_key),
            ).fetchone()
        return self._binding(row) if row else None

    def register_binding(self, target_id: str, item: dict) -> bool:
        """Create a binding. Existing bindings are immutable here; use status API to change state."""
        stamp = _now()
        with self.db.transaction() as conn:
            lifecycle = self._target_lifecycle(conn, target_id)
            requested_status = item.get("binding_status", "ACTIVE")
            if lifecycle == "RETIRED":
                raise ValueError(f"已退役目标不能新增绑定: {target_id}")
            if lifecycle == "PAUSED" and requested_status == "ACTIVE":
                raise ValueError(f"暂停目标不能新增活动绑定: {target_id}")

            existing = conn.execute(
                """SELECT target_id,binding_type,binding_key,binding_status,config_json
                   FROM evolution_target_bindings
                   WHERE target_id=? AND binding_type=? AND binding_key=?""",
                (target_id, item["binding_type"], item["binding_key"]),
            ).fetchone()
            if existing is not None:
                if _load(existing["config_json"], {}) != item.get("config", {}):
                    raise ValueError(
                        f"绑定定义冲突: {target_id}/{item['binding_type']}/{item['binding_key']}；"
                        "请使用显式配置更新接口"
                    )
                return False

            conn.execute(
                """INSERT INTO evolution_target_bindings(
                    target_id,binding_type,binding_key,binding_status,config_json,created_at,updated_at
                ) VALUES(?,?,?,?,?,?,?)""",
                (
                    target_id, item["binding_type"], item["binding_key"],
                    requested_status, _dump(item.get("config", {})), stamp, stamp,
                ),
            )
            self._event(conn, "EVOLUTION_TARGET_BINDING_REGISTERED", target_id, {
                "binding_type": item["binding_type"], "binding_key": item["binding_key"],
                "binding_status": requested_status,
            })
        return True

    def set_binding_status(self, target_id: str, binding_type: str, binding_key: str, status: str):
        status = str(status or "").upper()
        if status not in {"ACTIVE", "DISABLED"}:
            raise ValueError(f"不支持的 binding_status: {status}")
        stamp = _now()
        with self.db.transaction() as conn:
            lifecycle = self._target_lifecycle(conn, target_id)
            if status == "ACTIVE" and lifecycle != "ACTIVE":
                raise ValueError(
                    f"{lifecycle} 目标不能激活绑定: {target_id}"
                )
            row = conn.execute(
                """SELECT binding_status FROM evolution_target_bindings
                   WHERE target_id=? AND binding_type=? AND binding_key=?""",
                (target_id, binding_type, binding_key),
            ).fetchone()
            if row is None:
                raise KeyError(f"绑定不存在: {target_id}/{binding_type}/{binding_key}")
            previous = str(row["binding_status"])
            if previous == status:
                return self.get_target_binding(target_id, binding_type, binding_key)
            try:
                conn.execute(
                    """UPDATE evolution_target_bindings
                       SET binding_status=?,updated_at=?
                       WHERE target_id=? AND binding_type=? AND binding_key=?""",
                    (status, stamp, target_id, binding_type, binding_key),
                )
            except sqlite3.IntegrityError as exc:
                if "idx_evolution_target_bindings_unique_active" in str(exc) or "UNIQUE constraint failed" in str(exc):
                    raise ValueError(
                        f"活动绑定已被其他目标占用: {binding_type}/{binding_key}"
                    ) from exc
                raise
            self._event(conn, "EVOLUTION_TARGET_BINDING_STATUS_CHANGED", target_id, {
                "binding_type": binding_type,
                "binding_key": binding_key,
                "previous_status": previous,
                "binding_status": status,
            })
        return self.get_target_binding(target_id, binding_type, binding_key)

    def replace_dependencies(self, target_id: str, dependencies: list[dict]):
        stamp = _now()
        with self.db.transaction() as conn:
            lifecycle = self._target_lifecycle(conn, target_id)
            if lifecycle == "RETIRED":
                raise ValueError(f"已退役目标不能修改依赖: {target_id}")
            for item in dependencies:
                dependency_lifecycle = self._target_lifecycle(conn, item["depends_on_target_id"])
                if dependency_lifecycle == "RETIRED":
                    raise ValueError(f"不能依赖已退役目标: {item['depends_on_target_id']}")
            conn.execute(
                "DELETE FROM evolution_target_dependencies WHERE target_id=?", (target_id,)
            )
            for item in dependencies:
                conn.execute(
                    """INSERT INTO evolution_target_dependencies(
                        target_id,depends_on_target_id,dependency_type,impact_policy_json,created_at
                    ) VALUES(?,?,?,?,?)""",
                    (
                        target_id, item["depends_on_target_id"],
                        item.get("dependency_type", "REQUIRES"),
                        _dump(item.get("impact_policy", {})), stamp,
                    ),
                )
            self._event(conn, "EVOLUTION_TARGET_DEPENDENCIES_REPLACED", target_id, {
                "dependencies": [
                    {"target_id": item["depends_on_target_id"],
                     "dependency_type": item.get("dependency_type", "REQUIRES")}
                    for item in dependencies
                ]
            })

    def list_dependency_edges(self):
        with self.db.read() as conn:
            rows = conn.execute(
                """SELECT target_id,depends_on_target_id,dependency_type,
                          impact_policy_json,created_at
                   FROM evolution_target_dependencies
                   ORDER BY target_id,depends_on_target_id,dependency_type"""
            ).fetchall()
        return [
            {**dict(row), "impact_policy": _load(row["impact_policy_json"], {})}
            for row in rows
        ]

    def get_binding(self, binding_type: str, binding_key: str):
        """Resolve only the currently active global binding."""
        with self.db.read() as conn:
            row = conn.execute(
                """SELECT target_id,binding_type,binding_key,binding_status,config_json
                   FROM evolution_target_bindings
                   WHERE binding_type=? AND binding_key=? AND binding_status='ACTIVE'
                   ORDER BY target_id LIMIT 1""",
                (binding_type, binding_key),
            ).fetchone()
        return self._binding(row) if row else None
