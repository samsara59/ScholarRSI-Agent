"""Persistence for generic Evolution Runtime runs, steps, checkpoints and evidence."""
from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime, timezone
from typing import Any


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _dump(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _load(value: str | None, fallback):
    try:
        parsed = json.loads(value) if value else fallback
        return parsed if isinstance(parsed, type(fallback)) else fallback
    except (TypeError, ValueError):
        return fallback


_UNSET = object()


def _dict(value: Any, field: str) -> dict:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ValueError(f"{field} must be an object")
    return value


class EvolutionRunRepository:
    """Append-audited persistence for one Target/Track evolution lifecycle."""

    def __init__(self, database):
        self.db = database

    @staticmethod
    def request_fingerprint(*, target_id, track_id, adapter_id, adapter_version,
                            contract_version, execution_mode, project_id, session_id, input_payload,
                            baseline_version="", candidate_version=""):
        request = {
            "target_id": target_id,
            "track_id": track_id,
            "adapter_id": adapter_id,
            "adapter_version": adapter_version,
            "contract_version": contract_version,
            "execution_mode": execution_mode,
            "project_id": project_id,
            "session_id": session_id,
            "input": input_payload,
            "baseline_version": baseline_version,
            "candidate_version": candidate_version,
        }
        return hashlib.sha256(_dump(request).encode("utf-8")).hexdigest()

    @staticmethod
    def _run(row):
        if row is None:
            return None
        item = dict(row)
        item["input"] = _load(item.pop("input_json", "{}"), {})
        item["result"] = _load(item.pop("result_json", "{}"), {})
        return item

    @staticmethod
    def _step(row):
        if row is None:
            return None
        item = dict(row)
        item["input"] = _load(item.pop("input_json", "{}"), {})
        item["output"] = _load(item.pop("output_json", "{}"), {})
        item["idempotent"] = bool(item.get("idempotent"))
        return item

    @staticmethod
    def _metric(row):
        return dict(row) if row is not None else None

    @staticmethod
    def _artifact(row):
        if row is None:
            return None
        item = dict(row)
        item["metadata"] = _load(item.pop("metadata_json", "{}"), {})
        return item

    def _event(self, conn, event_type: str, run_id: str, payload: dict | None = None):
        conn.execute(
            """INSERT INTO events(
                id,project_id,session_id,event_type,entity_type,entity_id,payload_json,created_at
            ) VALUES(?,NULL,NULL,?,'evolution_run',?,?,?)""",
            (uuid.uuid4().hex, event_type, run_id, _dump(payload or {}), _now()),
        )

    def create_run(self, *, target_id: str, track_id: str | None, adapter_id: str,
                   adapter_version: str, contract_version: str, execution_mode: str,
                   project_id: str | None, session_id: str | None, idempotency_key: str,
                   request_fingerprint: str, input_payload: dict,
                   baseline_version: str = "", candidate_version: str = "") -> tuple[dict, bool]:
        input_payload = _dict(input_payload, "input_payload")
        mode = str(execution_mode or "").upper()
        if mode not in {"COMPOSITE", "GRANULAR"}:
            raise ValueError(f"Unsupported execution_mode: {mode}")
        if not target_id or not adapter_id or not adapter_version or not request_fingerprint:
            raise ValueError("target_id, adapter_id, adapter_version and request_fingerprint are required")
        if track_id is not None and not str(track_id).strip():
            raise ValueError("track_id cannot be blank; use None for target-level runs")
        key = str(idempotency_key or "").strip()
        stamp = _now()
        run_id = uuid.uuid4().hex
        with self.db.transaction() as conn:
            target = conn.execute(
                "SELECT lifecycle_status FROM evolution_targets WHERE target_id=?", (target_id,)
            ).fetchone()
            if target is None:
                raise KeyError(f"Evolution target not found: {target_id}")
            if target["lifecycle_status"] != "ACTIVE":
                raise ValueError(f"Evolution target is not ACTIVE: {target_id}")
            if track_id is not None:
                track = conn.execute(
                    """SELECT integration_status FROM evolution_target_tracks
                       WHERE target_id=? AND track_id=?""", (target_id, track_id)
                ).fetchone()
                if track is None:
                    raise KeyError(f"Evolution track not found: {target_id}/{track_id}")
                if track["integration_status"] in {"PLANNED", "BLOCKED"}:
                    raise ValueError(
                        f"Evolution track is not executable: {target_id}/{track_id} "
                        f"({track['integration_status']})"
                    )
            if project_id is not None and conn.execute(
                "SELECT 1 FROM projects WHERE id=?", (project_id,)
            ).fetchone() is None:
                raise KeyError(f"Project not found: {project_id}")
            if session_id is not None and conn.execute(
                "SELECT 1 FROM sessions WHERE id=?", (session_id,)
            ).fetchone() is None:
                raise KeyError(f"Session not found: {session_id}")

            if key:
                existing = conn.execute(
                    """SELECT * FROM evolution_runs
                       WHERE target_id=? AND ifnull(track_id,'')=? AND idempotency_key=?""",
                    (target_id, track_id or "", key),
                ).fetchone()
                if existing is not None:
                    if existing["request_fingerprint"] != request_fingerprint:
                        raise ValueError(
                            "Idempotency key conflict: same key was used with a different request fingerprint"
                        )
                    return self._run(existing), False

            conn.execute(
                """INSERT INTO evolution_runs(
                    run_id,target_id,track_id,project_id,session_id,adapter_id,adapter_version,
                    contract_version,execution_mode,status,current_stage,idempotency_key,
                    request_fingerprint,input_json,result_json,error_text,baseline_version,
                    candidate_version,created_at,started_at,updated_at,finished_at
                ) VALUES(?,?,?,?,?,?,?,?,?,'CREATED','',?,?,?,'{}','',?,?,?,NULL,?,NULL)""",
                (run_id, target_id, track_id, project_id, session_id, adapter_id,
                 adapter_version, contract_version, mode, key, request_fingerprint,
                 _dump(input_payload), str(baseline_version or ""),
                 str(candidate_version or ""), stamp, stamp),
            )
            self._event(conn, "EVOLUTION_RUN_CREATED", run_id, {
                "target_id": target_id, "track_id": track_id, "adapter_id": adapter_id,
                "execution_mode": mode, "request_fingerprint": request_fingerprint,
            })
        return self.get_run(run_id), True

    def get_run(self, run_id: str) -> dict | None:
        with self.db.read() as conn:
            row = conn.execute("SELECT * FROM evolution_runs WHERE run_id=?", (run_id,)).fetchone()
        return self._run(row)

    def list_runs(self, *, target_id: str | None = None, track_id: str | None = None,
                  statuses: list[str] | None = None, project_id: str | None | object = _UNSET,
                  limit: int = 100) -> list[dict]:
        limit = max(1, min(int(limit), 1000))
        clauses, params = [], []
        if target_id:
            clauses.append("target_id=?")
            params.append(target_id)
        if track_id is not None:
            clauses.append("track_id=?")
            params.append(track_id)
        if project_id is not _UNSET:
            if project_id is None:
                clauses.append("project_id IS NULL")
            else:
                clauses.append("project_id=?")
                params.append(str(project_id))
        if statuses:
            normalized = [str(x).upper() for x in statuses]
            placeholders = ",".join("?" for _ in normalized)
            clauses.append(f"status IN ({placeholders})")
            params.extend(normalized)
        sql = "SELECT * FROM evolution_runs"
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY created_at DESC,run_id DESC LIMIT ?"
        params.append(limit)
        with self.db.read() as conn:
            rows = conn.execute(sql, tuple(params)).fetchall()
        return [self._run(row) for row in rows]

    def transition_run(self, run_id: str, new_status: str, *, current_stage: str | None = None,
                       result: dict | None = None, error_text: str | None = None) -> dict:
        transitions = {
            "CREATED": {"QUEUED", "CANCELLED"},
            "QUEUED": {"RUNNING", "CANCELLED", "BLOCKED"},
            "RUNNING": {"WAITING_DEPENDENCY", "BLOCKED", "FAILED", "RECOVERY_REQUIRED", "COMPLETED", "CANCELLED"},
            "WAITING_DEPENDENCY": {"QUEUED", "RUNNING", "BLOCKED", "FAILED", "CANCELLED"},
            "BLOCKED": {"QUEUED", "CANCELLED", "RECOVERY_REQUIRED"},
            "FAILED": {"RECOVERY_REQUIRED"},
            "RECOVERY_REQUIRED": {"QUEUED", "CANCELLED"},
            "COMPLETED": set(),
            "CANCELLED": set(),
        }
        status = str(new_status or "").upper()
        if status not in transitions:
            raise ValueError(f"Unsupported run status: {status}")
        result = _dict(result, "result") if result is not None else None
        stamp = _now()
        with self.db.transaction() as conn:
            row = conn.execute("SELECT * FROM evolution_runs WHERE run_id=?", (run_id,)).fetchone()
            if row is None:
                raise KeyError(f"Evolution run not found: {run_id}")
            old = row["status"]
            if status not in transitions[old]:
                raise ValueError(f"Illegal Evolution Run transition: {old} -> {status}")
            if status == "COMPLETED":
                unfinished = conn.execute(
                    "SELECT COUNT(*) FROM evolution_run_steps WHERE run_id=? AND status='RUNNING'",
                    (run_id,),
                ).fetchone()[0]
                if unfinished:
                    raise ValueError("Cannot complete a run while a stage attempt is still RUNNING")
            started_at = row["started_at"] or (stamp if status == "RUNNING" else None)
            finished_at = stamp if status in {"FAILED", "COMPLETED", "CANCELLED"} else None
            effective_error = error_text
            if status in {"QUEUED", "RUNNING"} and effective_error is None:
                effective_error = ""
            conn.execute(
                """UPDATE evolution_runs SET status=?,current_stage=COALESCE(?,current_stage),
                   result_json=COALESCE(?,result_json),error_text=COALESCE(?,error_text),
                   started_at=?,updated_at=?,finished_at=? WHERE run_id=?""",
                (status, current_stage, _dump(result) if result is not None else None,
                 effective_error, started_at, stamp, finished_at, run_id),
            )
            self._event(conn, "EVOLUTION_RUN_STATUS_CHANGED", run_id, {
                "from": old, "to": status, "current_stage": current_stage or row["current_stage"],
            })
        return self.get_run(run_id)

    def start_step(self, run_id: str, stage_key: str, *, input_payload: dict | None = None,
                   idempotent: bool = False, compensation_key: str = "",
                   compensation_confirmed: bool = False) -> dict:
        stage = str(stage_key or "").strip().upper()
        if not stage or len(stage) > 64:
            raise ValueError("stage_key must be 1..64 characters")
        payload = _dict(input_payload, "input_payload")
        stamp, step_id = _now(), uuid.uuid4().hex
        with self.db.transaction() as conn:
            run = conn.execute("SELECT status FROM evolution_runs WHERE run_id=?", (run_id,)).fetchone()
            if run is None:
                raise KeyError(f"Evolution run not found: {run_id}")
            if run["status"] != "RUNNING":
                raise ValueError("A step can only start while the Evolution Run is RUNNING")
            previous = conn.execute(
                "SELECT * FROM evolution_run_steps WHERE run_id=? AND stage_key=? ORDER BY attempt DESC LIMIT 1",
                (run_id, stage),
            ).fetchone()
            if previous is not None and previous["status"] == "RUNNING":
                raise ValueError(f"Stage already has a running attempt: {stage}")
            if previous is not None and previous["status"] in {"FAILED", "BLOCKED"}:
                if bool(previous["idempotent"]) != bool(idempotent):
                    raise ValueError(f"Retry idempotency semantics cannot change for stage {stage}")
                if not bool(previous["idempotent"]):
                    if not previous["compensation_key"]:
                        raise ValueError(
                            f"Unsafe retry blocked for non-idempotent stage {stage}; manual reconciliation required"
                        )
                    if str(compensation_key or "") != previous["compensation_key"]:
                        raise ValueError(f"Compensation key mismatch for stage {stage}")
                    if not compensation_confirmed:
                        raise ValueError(
                            f"Compensation confirmation required before retrying stage {stage}"
                        )
            elif compensation_confirmed:
                raise ValueError("compensation_confirmed is only valid when retrying a compensated failed/blocked step")
            attempt = int(previous["attempt"]) + 1 if previous else 1
            conn.execute(
                """INSERT INTO evolution_run_steps(
                    step_id,run_id,stage_key,attempt,status,input_json,output_json,error_text,
                    idempotent,compensation_key,started_at,finished_at,created_at
                ) VALUES(?,?,?,?,'RUNNING',?,'{}','',?,?,?,NULL,?)""",
                (step_id, run_id, stage, attempt, _dump(payload), int(bool(idempotent)),
                 str(compensation_key or ""), stamp, stamp),
            )
            conn.execute(
                "UPDATE evolution_runs SET current_stage=?,updated_at=? WHERE run_id=?",
                (stage, stamp, run_id),
            )
            self._event(conn, "EVOLUTION_RUN_STEP_STARTED", run_id, {
                "step_id": step_id, "stage_key": stage, "attempt": attempt,
            })
            row = conn.execute("SELECT * FROM evolution_run_steps WHERE step_id=?", (step_id,)).fetchone()
        return self._step(row)

    def finish_step(self, step_id: str, status: str, *, output_payload: dict | None = None,
                    error_text: str = "") -> dict:
        status = str(status or "").upper()
        if status not in {"SUCCEEDED", "FAILED", "SKIPPED", "BLOCKED", "NOT_EMITTED"}:
            raise ValueError(f"Unsupported terminal step status: {status}")
        output = _dict(output_payload, "output_payload") if output_payload is not None else {}
        stamp = _now()
        with self.db.transaction() as conn:
            row = conn.execute("SELECT * FROM evolution_run_steps WHERE step_id=?", (step_id,)).fetchone()
            if row is None:
                raise KeyError(f"Evolution step not found: {step_id}")
            if row["status"] != "RUNNING":
                raise ValueError(f"Only RUNNING steps can finish: {row['status']}")
            parent = conn.execute(
                "SELECT status FROM evolution_runs WHERE run_id=?", (row["run_id"],)
            ).fetchone()
            if parent is None or parent["status"] not in {"RUNNING", "RECOVERY_REQUIRED", "BLOCKED"}:
                raise ValueError("Step can only be reconciled while its parent run is active, blocked or recovery-required")
            conn.execute(
                "UPDATE evolution_run_steps SET status=?,output_json=?,error_text=?,finished_at=? WHERE step_id=?",
                (status, _dump(output), str(error_text or ""), stamp, step_id),
            )
            self._event(conn, "EVOLUTION_RUN_STEP_FINISHED", row["run_id"], {
                "step_id": step_id, "stage_key": row["stage_key"],
                "attempt": row["attempt"], "status": status,
            })
            updated = conn.execute("SELECT * FROM evolution_run_steps WHERE step_id=?", (step_id,)).fetchone()
        return self._step(updated)

    def list_steps(self, run_id: str) -> list[dict]:
        with self.db.read() as conn:
            rows = conn.execute(
                "SELECT * FROM evolution_run_steps WHERE run_id=? ORDER BY created_at,stage_key,attempt",
                (run_id,),
            ).fetchall()
        return [self._step(row) for row in rows]

    def save_checkpoint(self, run_id: str, *, stage_key: str, checkpoint_key: str,
                        payload: dict, step_id: str | None = None) -> dict:
        stage = str(stage_key or "").strip().upper()
        key = str(checkpoint_key or "").strip()
        if not stage or not key:
            raise ValueError("stage_key and checkpoint_key are required")
        payload = _dict(payload, "payload")
        encoded = _dump(payload)
        digest = hashlib.sha256(encoded.encode("utf-8")).hexdigest()
        checkpoint_id, stamp = uuid.uuid4().hex, _now()
        with self.db.transaction() as conn:
            run = conn.execute("SELECT status FROM evolution_runs WHERE run_id=?", (run_id,)).fetchone()
            if run is None:
                raise KeyError(f"Evolution run not found: {run_id}")
            if run["status"] not in {"RUNNING", "RECOVERY_REQUIRED", "BLOCKED"}:
                raise ValueError("Checkpoint can only be saved for active, blocked or recovery-required runs")
            if step_id is not None:
                step = conn.execute(
                    "SELECT run_id FROM evolution_run_steps WHERE step_id=?", (step_id,)
                ).fetchone()
                if step is None or step["run_id"] != run_id:
                    raise ValueError("Checkpoint step_id must belong to the same run")
                step_status = conn.execute(
                    "SELECT status FROM evolution_run_steps WHERE step_id=?", (step_id,)
                ).fetchone()["status"]
                if step_status not in {"RUNNING", "SUCCEEDED"}:
                    raise ValueError("Checkpoint step must be RUNNING or SUCCEEDED")
            existing = conn.execute(
                "SELECT * FROM evolution_run_checkpoints WHERE run_id=? AND checkpoint_key=?",
                (run_id, key),
            ).fetchone()
            if existing is not None:
                if existing["payload_sha256"] != digest or existing["stage_key"] != stage:
                    raise ValueError("Checkpoint key conflict: existing checkpoint payload differs")
                item = dict(existing)
                item["payload"] = _load(item.pop("payload_json"), {})
                return item
            conn.execute(
                """INSERT INTO evolution_run_checkpoints(
                    checkpoint_id,run_id,step_id,stage_key,checkpoint_key,payload_json,payload_sha256,created_at
                ) VALUES(?,?,?,?,?,?,?,?)""",
                (checkpoint_id, run_id, step_id, stage, key, encoded, digest, stamp),
            )
            self._event(conn, "EVOLUTION_RUN_CHECKPOINT_SAVED", run_id, {
                "checkpoint_id": checkpoint_id, "stage_key": stage,
                "checkpoint_key": key, "payload_sha256": digest,
            })
            row = conn.execute(
                "SELECT * FROM evolution_run_checkpoints WHERE checkpoint_id=?", (checkpoint_id,)
            ).fetchone()
        item = dict(row)
        item["payload"] = _load(item.pop("payload_json"), {})
        return item

    def latest_checkpoint(self, run_id: str) -> dict | None:
        with self.db.read() as conn:
            row = conn.execute(
                "SELECT * FROM evolution_run_checkpoints WHERE run_id=? ORDER BY created_at DESC,checkpoint_id DESC LIMIT 1",
                (run_id,),
            ).fetchone()
        if row is None:
            return None
        item = dict(row)
        item["payload"] = _load(item.pop("payload_json"), {})
        return item

    def record_metric(self, run_id: str, *, metric_key: str, metric_value: float,
                      role: str, track_id: str | None = None, metric_direction: str = "UNKNOWN",
                      benchmark_id: str = "", benchmark_version: str = "",
                      evaluator_id: str = "", evaluator_version: str = "",
                      dataset_id: str = "", dataset_version: str = "", sample_scope: str = "") -> dict:
        import math
        key, role, direction = str(metric_key or "").strip(), str(role or "").upper(), str(metric_direction or "UNKNOWN").upper()
        value = float(metric_value)
        if not key or not math.isfinite(value):
            raise ValueError("metric_key is required and metric_value must be finite")
        if role not in {"BASELINE", "CANDIDATE", "DELTA", "AUXILIARY"}:
            raise ValueError(f"Unsupported metric role: {role}")
        if direction not in {"HIGHER_BETTER", "LOWER_BETTER", "TARGET_RANGE", "UNKNOWN"}:
            raise ValueError(f"Unsupported metric direction: {direction}")
        metric_id, stamp = uuid.uuid4().hex, _now()
        with self.db.transaction() as conn:
            run = conn.execute("SELECT target_id,track_id FROM evolution_runs WHERE run_id=?", (run_id,)).fetchone()
            if run is None:
                raise KeyError(f"Evolution run not found: {run_id}")
            if run["track_id"] is not None and track_id is not None and track_id != run["track_id"]:
                raise ValueError("Metric track_id cannot differ from the run track")
            actual_track = track_id if track_id is not None else run["track_id"]
            if actual_track is not None and conn.execute(
                "SELECT 1 FROM evolution_target_tracks WHERE target_id=? AND track_id=?",
                (run["target_id"], actual_track),
            ).fetchone() is None:
                raise ValueError("Metric track_id must belong to the run target")
            conn.execute(
                """INSERT INTO evolution_run_metrics(
                    metric_id,run_id,target_id,track_id,metric_key,metric_value,metric_direction,
                    benchmark_id,benchmark_version,evaluator_id,evaluator_version,dataset_id,
                    dataset_version,sample_scope,role,recorded_at
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (metric_id, run_id, run["target_id"], actual_track, key, value, direction,
                 str(benchmark_id or ""), str(benchmark_version or ""), str(evaluator_id or ""),
                 str(evaluator_version or ""), str(dataset_id or ""), str(dataset_version or ""),
                 str(sample_scope or ""), role, stamp),
            )
            self._event(conn, "EVOLUTION_RUN_METRIC_RECORDED", run_id, {
                "metric_id": metric_id, "metric_key": key, "role": role,
                "benchmark_id": str(benchmark_id or ""),
                "benchmark_version": str(benchmark_version or ""),
                "evaluator_id": str(evaluator_id or ""),
                "evaluator_version": str(evaluator_version or ""),
                "dataset_id": str(dataset_id or ""),
                "dataset_version": str(dataset_version or ""),
            })
            row = conn.execute("SELECT * FROM evolution_run_metrics WHERE metric_id=?", (metric_id,)).fetchone()
        return self._metric(row)

    def recovery_plan(self, run_id: str) -> dict:
        """Classify unfinished/failed steps; never silently replay unsafe side effects."""
        run = self.get_run(run_id)
        if run is None:
            raise KeyError(f"Evolution run not found: {run_id}")
        steps = self.list_steps(run_id)
        actions = []
        for step in steps:
            if step["status"] == "SUCCEEDED":
                action = "REUSE_CHECKPOINT_OR_OUTPUT"
            elif step["status"] in {"FAILED", "BLOCKED"}:
                if step["idempotent"]:
                    action = "SAFE_TO_RETRY"
                elif step["compensation_key"]:
                    action = "COMPENSATE_BEFORE_RETRY"
                else:
                    action = "MANUAL_RECONCILIATION_REQUIRED"
            elif step["status"] == "RUNNING":
                if step["idempotent"]:
                    action = "SAFE_TO_RETRY_AFTER_PROCESS_CHECK"
                elif step["compensation_key"]:
                    action = "PROCESS_CHECK_THEN_COMPENSATE"
                else:
                    action = "MANUAL_RECONCILIATION_REQUIRED"
            else:
                action = "NO_AUTOMATIC_ACTION"
            actions.append({
                "step_id": step["step_id"], "stage_key": step["stage_key"],
                "attempt": step["attempt"], "status": step["status"],
                "action": action,
            })
        action_set = {item["action"] for item in actions}
        return {
            "run_id": run_id, "run_status": run["status"],
            "latest_checkpoint": self.latest_checkpoint(run_id),
            "steps": actions,
            "automatic_retry_permitted": action_set.issubset({
                "REUSE_CHECKPOINT_OR_OUTPUT", "SAFE_TO_RETRY", "NO_AUTOMATIC_ACTION"
            }),
            "process_state_check_required": bool(action_set & {
                "SAFE_TO_RETRY_AFTER_PROCESS_CHECK", "PROCESS_CHECK_THEN_COMPENSATE"
            }),
            "compensation_required": bool(action_set & {
                "COMPENSATE_BEFORE_RETRY", "PROCESS_CHECK_THEN_COMPENSATE"
            }),
            "manual_reconciliation_required": "MANUAL_RECONCILIATION_REQUIRED" in action_set,
        }

    def list_metrics(self, *, target_id: str, track_id: str | None = None,
                     metric_key: str | None = None, benchmark_id: str | None = None,
                     benchmark_version: str | None = None, evaluator_id: str | None = None,
                     evaluator_version: str | None = None, dataset_id: str | None = None,
                     dataset_version: str | None = None, project_id: str | None | object = _UNSET,
                     limit: int = 1000) -> list[dict]:
        clauses, params = ["m.target_id=?"], [target_id]
        for column, value in (
            ("track_id", track_id), ("metric_key", metric_key), ("benchmark_id", benchmark_id),
            ("benchmark_version", benchmark_version), ("evaluator_id", evaluator_id),
            ("evaluator_version", evaluator_version), ("dataset_id", dataset_id),
            ("dataset_version", dataset_version),
        ):
            if value is not None:
                clauses.append(f"m.{column}=?")
                params.append(value)
        sql = "SELECT m.* FROM evolution_run_metrics AS m"
        if project_id is not _UNSET:
            sql += " JOIN evolution_runs AS r ON r.run_id=m.run_id"
            if project_id is None:
                clauses.append("r.project_id IS NULL")
            else:
                clauses.append("r.project_id=?")
                params.append(str(project_id))
        params.append(max(1, min(int(limit), 5000)))
        sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY m.recorded_at,m.metric_id LIMIT ?"
        with self.db.read() as conn:
            rows = conn.execute(sql, tuple(params)).fetchall()
        return [self._metric(row) for row in rows]

    def record_artifact(self, run_id: str, *, artifact_type: str, artifact_ref: str,
                        track_id: str | None = None, artifact_version: str = "",
                        sha256: str = "", metadata: dict | None = None) -> dict:
        kind, ref = str(artifact_type or "").strip().upper(), str(artifact_ref or "").strip()
        if not kind or not ref:
            raise ValueError("artifact_type and artifact_ref are required")
        digest = str(sha256 or "").lower()
        if digest and (len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest)):
            raise ValueError("sha256 must be a 64-character hexadecimal digest")
        meta = _dict(metadata, "metadata")
        with self.db.transaction() as conn:
            run = conn.execute("SELECT target_id,track_id FROM evolution_runs WHERE run_id=?", (run_id,)).fetchone()
            if run is None:
                raise KeyError(f"Evolution run not found: {run_id}")
            if run["track_id"] is not None and track_id is not None and track_id != run["track_id"]:
                raise ValueError("Artifact track_id cannot differ from the run track")
            actual_track = track_id if track_id is not None else run["track_id"]
            if actual_track is not None and conn.execute(
                "SELECT 1 FROM evolution_target_tracks WHERE target_id=? AND track_id=?",
                (run["target_id"], actual_track),
            ).fetchone() is None:
                raise ValueError("Artifact track_id must belong to the run target")
            existing = conn.execute(
                """SELECT * FROM evolution_run_artifacts WHERE run_id=? AND artifact_type=?
                   AND artifact_ref=? AND artifact_version=?""",
                (run_id, kind, ref, str(artifact_version or "")),
            ).fetchone()
            if existing is not None:
                if existing["sha256"] != digest or _load(existing["metadata_json"], {}) != meta:
                    raise ValueError("Artifact reference conflict: same ref/version has different evidence")
                item = self._artifact(existing)
                return item
            artifact_id, stamp = uuid.uuid4().hex, _now()
            conn.execute(
                """INSERT INTO evolution_run_artifacts(
                    artifact_id,run_id,target_id,track_id,artifact_type,artifact_ref,
                    artifact_version,sha256,metadata_json,created_at
                ) VALUES(?,?,?,?,?,?,?,?,?,?)""",
                (artifact_id, run_id, run["target_id"], actual_track, kind, ref,
                 str(artifact_version or ""), digest, _dump(meta), stamp),
            )
            self._event(conn, "EVOLUTION_RUN_ARTIFACT_LINKED", run_id, {
                "artifact_id": artifact_id, "artifact_type": kind,
                "artifact_ref": ref, "artifact_version": str(artifact_version or ""),
                "sha256": digest,
            })
            row = conn.execute("SELECT * FROM evolution_run_artifacts WHERE artifact_id=?", (artifact_id,)).fetchone()
        return self._artifact(row)

    def list_artifacts(self, run_id: str) -> list[dict]:
        with self.db.read() as conn:
            rows = conn.execute(
                "SELECT * FROM evolution_run_artifacts WHERE run_id=? ORDER BY created_at,artifact_id",
                (run_id,),
            ).fetchall()
        return [self._artifact(row) for row in rows]
