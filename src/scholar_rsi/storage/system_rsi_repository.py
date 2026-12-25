from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone


def now():
    return datetime.now(timezone.utc).isoformat()


def dump(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def load(value, fallback=None):
    try:
        return json.loads(value) if value else (fallback if fallback is not None else {})
    except (TypeError, ValueError):
        return fallback if fallback is not None else {}


class SystemRSIRepository:
    """P9 persistence on the existing ScholarRSI core database."""

    ALLOWED_TYPES = {
        "PROMPT", "WORKFLOW", "EVALUATOR",
        "MODEL", "ARCHITECTURE", "POLICY",
    }

    def __init__(self, database):
        self.db = database

    def _event(self, conn, event_type, entity_type, entity_id,
               project_id=None, payload=None):
        conn.execute(
            """
            INSERT INTO events(
                id, project_id, session_id, event_type,
                entity_type, entity_id, payload_json, created_at
            ) VALUES(?,?,?,?,?,?,?,?)
            """,
            (
                str(uuid.uuid4()), project_id, None, event_type,
                entity_type, entity_id, dump(payload or {}), now(),
            ),
        )

    @staticmethod
    def _candidate(row):
        if row is None:
            return None
        item = dict(row)
        item["change"] = load(item.pop("change_json", "{}"), {})
        return item

    @staticmethod
    def _evaluation(row):
        if row is None:
            return None
        item = dict(row)
        item["baseline_metrics"] = load(
            item.pop("baseline_metrics_json", "{}"), {}
        )
        item["candidate_metrics"] = load(
            item.pop("candidate_metrics_json", "{}"), {}
        )
        item["evidence"] = load(
            item.pop("evidence_json", "[]"), []
        )
        return item

    def record_cycle_event(self, run_id, project_id, stage, status, message, details=None):
        """Persist stage transitions for the live RSI cycle without a schema migration."""
        with self.db.transaction() as conn:
            self._event(
                conn,
                "SYSTEM_RSI_CYCLE_STAGE",
                "system_rsi_cycle",
                run_id,
                project_id,
                {
                    "run_id": run_id,
                    "stage": stage,
                    "status": status,
                    "message": str(message),
                    "details": details or {},
                },
            )

    def list_cycle_events(self, project_id=None, limit=200):
        with self.db.read() as conn:
            if project_id:
                rows = conn.execute(
                    """
                    SELECT id, entity_id, payload_json, created_at
                    FROM events
                    WHERE event_type='SYSTEM_RSI_CYCLE_STAGE' AND project_id=?
                    ORDER BY created_at DESC LIMIT ?
                    """,
                    (project_id, max(1, min(int(limit), 1000))),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT id, entity_id, payload_json, created_at
                    FROM events
                    WHERE event_type='SYSTEM_RSI_CYCLE_STAGE'
                    ORDER BY created_at DESC LIMIT ?
                    """,
                    (max(1, min(int(limit), 1000)),),
                ).fetchall()
        return [
            {
                "id": row["id"], "run_id": row["entity_id"],
                "payload": load(row["payload_json"], {}),
                "created_at": row["created_at"],
            }
            for row in rows
        ]

    def register_candidate(
        self, *, project_id, candidate_type, target_key,
        baseline_version, candidate_version, change, rationale
    ):
        candidate_type = candidate_type.upper()

        if candidate_type not in self.ALLOWED_TYPES:
            raise ValueError("不支持的候选类型")

        if not target_key.strip():
            raise ValueError("target_key 不能为空")

        if not isinstance(change, dict) or not change:
            raise ValueError("候选改动必须是非空 JSON 对象")

        candidate_id = str(uuid.uuid4())
        stamp = now()

        with self.db.transaction() as conn:
            if project_id and not conn.execute(
                "SELECT 1 FROM projects WHERE id=?",
                (project_id,),
            ).fetchone():
                raise KeyError(project_id)

            conn.execute(
                """
                INSERT INTO evolution_candidates(
                    id, project_id, candidate_type, target_key,
                    baseline_version, candidate_version,
                    change_json, rationale, status,
                    created_at, updated_at
                )
                VALUES(?,?,?,?,?,?,?,?,'DRAFT',?,?)
                """,
                (
                    candidate_id, project_id, candidate_type, target_key,
                    baseline_version, candidate_version,
                    dump(change), rationale, stamp, stamp,
                ),
            )

            self._event(
                conn, "SYSTEM_RSI_CANDIDATE_REGISTERED",
                "evolution_candidate", candidate_id, project_id,
                {"candidate_type": candidate_type, "target_key": target_key},
            )

            row = conn.execute(
                "SELECT * FROM evolution_candidates WHERE id=?",
                (candidate_id,),
            ).fetchone()

        return self._candidate(row)

    def get_candidate(self, candidate_id):
        with self.db.read() as conn:
            row = conn.execute(
                "SELECT * FROM evolution_candidates WHERE id=?",
                (candidate_id,),
            ).fetchone()
        return self._candidate(row)

    def list_candidates(self, project_id=None, limit=500):
        with self.db.read() as conn:
            if project_id:
                rows = conn.execute(
                    """
                    SELECT * FROM evolution_candidates
                    WHERE project_id=? OR project_id IS NULL
                    ORDER BY created_at DESC LIMIT ?
                    """,
                    (project_id, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT * FROM evolution_candidates
                    ORDER BY created_at DESC LIMIT ?
                    """,
                    (limit,),
                ).fetchall()

        return [self._candidate(x) for x in rows]

    def list_evaluations(self, candidate_id):
        with self.db.read() as conn:
            rows = conn.execute(
                """
                SELECT * FROM evolution_evaluations
                WHERE candidate_id=?
                ORDER BY created_at DESC
                """,
                (candidate_id,),
            ).fetchall()
        return [self._evaluation(x) for x in rows]


    def lessons(self):
        with self.db.read() as conn:
            rows = conn.execute(
                "SELECT * FROM evolution_candidates WHERE target_key='paper.lesson' "
                "ORDER BY created_at DESC"
            ).fetchall()
        return [self._candidate(row) for row in rows]

    def update_lesson(self, candidate_id, event, operation):
        """Validate current state, update scope and record a decision atomically."""
        with self.db.transaction() as conn:
            item = self._candidate(conn.execute(
                "SELECT * FROM evolution_candidates WHERE id=? AND target_key='paper.lesson'",
                (candidate_id,),
            ).fetchone())
            if not item:
                raise KeyError("找不到经验")
            details = operation(item, conn)
            conn.execute(
                "UPDATE evolution_candidates SET change_json=?,status=?,updated_at=? WHERE id=?",
                (dump(item["change"]), item["status"], now(), candidate_id),
            )
            self._event(conn, "LESSON_" + event.upper(), "evolution_candidate",
                        candidate_id, item["project_id"], details)
            if event == "feedback":
                decision = {"命中": "PASS", "误报": "FAIL", "遗漏": "FAIL"}[details["verdict"]]
                conn.execute(
                    "INSERT INTO evolution_evaluations(id,candidate_id,evaluator,suite_name,"
                    "decision,evidence_json,created_at) VALUES(?,?,?,?,?,?,?)",
                    (str(uuid.uuid4()), candidate_id, "human", "paper-transfer",
                     decision, dump([details]), now()),
                )
            return item
