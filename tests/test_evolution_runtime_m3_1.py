"""M3.1 generic Evolution Runtime contracts and persistence tests."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from scholar_rsi.storage import Database
from scholar_rsi.evolution.registry import EvolutionTargetRegistryService
from scholar_rsi.evolution.runtime import EvolutionRuntimeService


class CompositeProbeAdapter:
    adapter_id = "tests.composite"
    version = "1.0.0"
    execution_mode = "COMPOSITE"

    def supports(self, target_id, track_id):
        return target_id == "research.probe" and track_id == "prompt"

    def execute(self, context, emit):
        return {"not_used_in_m3_1": True}


class EvolutionRuntimeM31Tests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="scholarrsi_m3_1_")
        self.db = Database(Path(self.temp.name) / "core" / "scholar_rsi.sqlite3")
        self.targets = EvolutionTargetRegistryService(self.db)
        target = self.targets.register_target(
            target_id="research.probe", target_type="AGENT", display_name="Probe Agent",
            integration_status="ADAPTER_READY",
        )
        self.targets.register_track(
            target["target_id"], track_id="prompt", track_type="PROMPT",
            display_name="Prompt Track", integration_status="ADAPTER_READY",
        )
        self.runtime = EvolutionRuntimeService(self.db, registry_service=self.targets)
        self.adapter = CompositeProbeAdapter()
        self.runtime.register_adapter(
            self.adapter, supported_targets=["research.probe"],
            supported_tracks=["prompt"], capabilities=["test"],
        )

    def tearDown(self):
        self.temp.cleanup()

    def create(self, key="run-1", payload=None):
        return self.runtime.create_run(
            target_id="research.probe", track_id="prompt",
            adapter_id="tests.composite", adapter_version="1.0.0",
            idempotency_key=key, input_payload=payload or {"mode": "probe"},
            baseline_version="baseline-v1", candidate_version="candidate-v2",
        )

    def test_p2_runtime_exposes_generic_evolution_runtime_on_same_database(self):
        from scholar_rsi.services.runtime import P2Runtime
        runtime = P2Runtime(
            Path(self.temp.name) / "runtime" / "scholar_rsi.sqlite3",
            Path(self.temp.name) / "runtime" / "backups",
        )
        try:
            self.assertIsInstance(runtime.evolution_runtime, EvolutionRuntimeService)
            self.assertEqual(runtime.evolution_runtime.repository.db.path, runtime.database.path)
            self.assertEqual(runtime.evolution_targets.get_target("scholar.critic")["target_id"], "scholar.critic")
            descriptors = {item.adapter_id: item for item in runtime.evolution_runtime.adapters.describe()}
            self.assertEqual(set(descriptors), {"scholar.p9.prompt"})
            self.assertEqual(descriptors["scholar.p9.prompt"].supported_targets, ("scholar.critic",))
            self.assertEqual(descriptors["scholar.p9.prompt"].supported_tracks, ("prompt",))
            self.assertIn("rollback", descriptors["scholar.p9.prompt"].capabilities)
        finally:
            runtime.shutdown()

    def test_schema_migrates_additively_from_v11_and_preserves_registry(self):
        with self.db.transaction() as conn:
            for table in (
                "evolution_run_artifacts", "evolution_run_metrics", "evolution_run_checkpoints",
                "evolution_run_steps", "evolution_runs",
            ):
                conn.execute(f"DROP TABLE IF EXISTS {table}")
            conn.execute("DELETE FROM schema_migrations WHERE version=12")
            conn.execute("PRAGMA user_version=11")
        upgraded = Database(self.db.path)
        with upgraded.read() as conn:
            self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], 12)
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        self.assertTrue({
            "evolution_targets", "evolution_target_tracks", "evolution_runs",
            "evolution_run_steps", "evolution_run_checkpoints",
            "evolution_run_metrics", "evolution_run_artifacts",
        }.issubset(tables))
        self.assertEqual(self.targets.get_target("research.probe")["display_name"], "Probe Agent")
        self.assertTrue(upgraded.integrity_check()["ok"])

    def test_run_creation_and_idempotent_replay(self):
        first = self.create()
        replay = self.create()
        self.assertTrue(first["created"])
        self.assertFalse(replay["created"])
        self.assertEqual(first["run_id"], replay["run_id"])
        stored = self.runtime.get_run(first["run_id"])
        self.assertEqual(stored["status"], "CREATED")
        self.assertEqual(stored["baseline_version"], "baseline-v1")
        self.assertEqual(stored["candidate_version"], "candidate-v2")
        context = self.runtime.context(first["run_id"])
        self.assertEqual(context.baseline_version, "baseline-v1")

    def test_idempotency_key_with_different_request_is_rejected(self):
        self.create(key="same-key", payload={"value": 1})
        with self.assertRaisesRegex(ValueError, "fingerprint"):
            self.create(key="same-key", payload={"value": 2})

    def test_unregistered_or_unsupported_adapter_is_rejected(self):
        with self.assertRaisesRegex(KeyError, "not registered"):
            self.runtime.create_run(
                target_id="research.probe", track_id="prompt",
                adapter_id="missing", adapter_version="1",
            )
        class OtherAdapter(CompositeProbeAdapter):
            adapter_id = "tests.other"
            def supports(self, target_id, track_id):
                return False
        self.runtime.register_adapter(OtherAdapter())
        with self.assertRaisesRegex(ValueError, "does not support"):
            self.runtime.create_run(
                target_id="research.probe", track_id="prompt",
                adapter_id="tests.other", adapter_version="1.0.0",
            )

    def test_illegal_run_transition_is_rejected(self):
        run = self.create()
        run_id = run["run_id"]
        with self.assertRaisesRegex(ValueError, "Illegal"):
            self.runtime.complete(run_id)
        self.runtime.queue(run_id)
        self.runtime.start(run_id)
        self.runtime.complete(run_id, result={"decision": "NOT_EVALUATED"})
        self.assertEqual(self.runtime.get_run(run_id)["status"], "COMPLETED")
        with self.assertRaisesRegex(ValueError, "Illegal"):
            self.runtime.cancel(run_id)

    def test_run_cannot_complete_with_running_step(self):
        run_id = self.create()["run_id"]
        self.runtime.queue(run_id)
        self.runtime.start(run_id)
        self.runtime.start_step(run_id, "OBSERVE")
        with self.assertRaisesRegex(ValueError, "stage attempt is still RUNNING"):
            self.runtime.complete(run_id)

    def test_step_attempts_checkpoint_and_recovery(self):
        run = self.create()
        run_id = run["run_id"]
        self.runtime.queue(run_id)
        self.runtime.start(run_id)
        step = self.runtime.start_step(run_id, "OBSERVE", idempotent=True)
        self.runtime.finish_step(step["step_id"], "SUCCEEDED", output_payload={"seen": 3})
        checkpoint = self.runtime.save_checkpoint(
            run_id, stage_key="OBSERVE", checkpoint_key="observe-v1",
            payload={"cursor": 3}, step_id=step["step_id"],
        )
        self.assertEqual(checkpoint["payload"]["cursor"], 3)
        self.assertEqual(self.runtime.latest_checkpoint(run_id)["payload_sha256"], checkpoint["payload_sha256"])
        self.runtime.require_recovery(run_id, reason="test recovery")
        self.runtime.resume(run_id)
        self.runtime.start(run_id)
        retry = self.runtime.start_step(run_id, "OBSERVE", idempotent=True)
        self.assertEqual(retry["attempt"], 2)

    def test_recovery_plan_never_auto_replays_non_idempotent_side_effect(self):
        run_id = self.create()["run_id"]
        self.runtime.queue(run_id)
        self.runtime.start(run_id)
        self.runtime.start_step(run_id, "RELEASE", idempotent=False)
        self.runtime.require_recovery(run_id, reason="simulated interruption")
        plan = self.runtime.recovery_plan(run_id)
        self.assertFalse(plan["automatic_retry_permitted"])
        self.assertTrue(plan["manual_reconciliation_required"])
        self.assertEqual(plan["steps"][0]["action"], "MANUAL_RECONCILIATION_REQUIRED")

    def test_recovery_plan_allows_retry_only_for_explicitly_idempotent_step(self):
        run_id = self.create()["run_id"]
        self.runtime.queue(run_id)
        self.runtime.start(run_id)
        self.runtime.start_step(run_id, "OBSERVE", idempotent=True)
        self.runtime.require_recovery(run_id, reason="simulated interruption")
        plan = self.runtime.recovery_plan(run_id)
        self.assertFalse(plan["automatic_retry_permitted"])
        self.assertTrue(plan["process_state_check_required"])
        self.assertEqual(plan["steps"][0]["action"], "SAFE_TO_RETRY_AFTER_PROCESS_CHECK")

    def test_non_idempotent_retry_requires_declared_and_confirmed_compensation(self):
        run_id = self.create()["run_id"]
        self.runtime.queue(run_id)
        self.runtime.start(run_id)
        first = self.runtime.start_step(
            run_id, "RELEASE", idempotent=False, compensation_key="rollback.prompt"
        )
        self.runtime.finish_step(first["step_id"], "FAILED", error_text="simulated failure")
        with self.assertRaisesRegex(ValueError, "Compensation confirmation"):
            self.runtime.start_step(run_id, "RELEASE", idempotent=False,
                                    compensation_key="rollback.prompt")
        retry = self.runtime.start_step(
            run_id, "RELEASE", idempotent=False,
            compensation_key="rollback.prompt", compensation_confirmed=True,
        )
        self.assertEqual(retry["attempt"], 2)

    def test_retry_cannot_change_idempotency_semantics(self):
        run_id = self.create()["run_id"]
        self.runtime.queue(run_id)
        self.runtime.start(run_id)
        first = self.runtime.start_step(run_id, "OBSERVE", idempotent=True)
        self.runtime.finish_step(first["step_id"], "FAILED", error_text="retry probe")
        with self.assertRaisesRegex(ValueError, "idempotency semantics"):
            self.runtime.start_step(run_id, "OBSERVE", idempotent=False)

    def test_non_idempotent_retry_without_compensation_is_blocked(self):
        run_id = self.create()["run_id"]
        self.runtime.queue(run_id)
        self.runtime.start(run_id)
        first = self.runtime.start_step(run_id, "RELEASE", idempotent=False)
        self.runtime.finish_step(first["step_id"], "FAILED", error_text="simulated failure")
        with self.assertRaisesRegex(ValueError, "manual reconciliation"):
            self.runtime.start_step(run_id, "RELEASE", idempotent=False)

    def test_metrics_are_scoped_to_benchmark_evaluator_and_dataset_versions(self):
        run = self.create()
        run_id = run["run_id"]
        metric = self.runtime.record_metric(
            run_id, metric_key="critic_quality", metric_value=0.81,
            role="CANDIDATE", metric_direction="HIGHER_BETTER",
            benchmark_id="mentor-gold", benchmark_version="v3",
            evaluator_id="blind-judge", evaluator_version="v2",
            dataset_id="holdout", dataset_version="2026-12",
        )
        self.assertEqual(metric["metric_value"], 0.81)
        found = self.runtime.list_metrics(
            target_id="research.probe", track_id="prompt", metric_key="critic_quality",
            benchmark_id="mentor-gold", benchmark_version="v3",
            evaluator_id="blind-judge", evaluator_version="v2",
            dataset_id="holdout", dataset_version="2026-12",
        )
        self.assertEqual(len(found), 1)
        self.assertEqual(len(self.runtime.list_metrics(
            target_id="research.probe", benchmark_id="mentor-gold", benchmark_version="v2"
        )), 0)

    def test_track_scoped_run_cannot_record_evidence_for_another_track(self):
        self.targets.register_track(
            "research.probe", track_id="weight", track_type="WEIGHT",
            display_name="Weight Track", integration_status="ADAPTER_READY",
        )
        run_id = self.create()["run_id"]
        with self.assertRaisesRegex(ValueError, "cannot differ from the run track"):
            self.runtime.record_metric(
                run_id, metric_key="probe", metric_value=1.0,
                role="CANDIDATE", track_id="weight",
            )
        with self.assertRaisesRegex(ValueError, "cannot differ from the run track"):
            self.runtime.record_artifact(
                run_id, artifact_type="MODEL", artifact_ref="model-1", track_id="weight"
            )

    def test_artifact_reference_is_idempotent_but_conflict_is_rejected(self):
        run_id = self.create()["run_id"]
        item = self.runtime.record_artifact(
            run_id, artifact_type="PROMPT_CANDIDATE", artifact_ref="candidate-1",
            artifact_version="v1", sha256="a" * 64, metadata={"source": "test"},
        )
        replay = self.runtime.record_artifact(
            run_id, artifact_type="PROMPT_CANDIDATE", artifact_ref="candidate-1",
            artifact_version="v1", sha256="a" * 64, metadata={"source": "test"},
        )
        self.assertEqual(item["artifact_id"], replay["artifact_id"])
        with self.assertRaisesRegex(ValueError, "conflict"):
            self.runtime.record_artifact(
                run_id, artifact_type="PROMPT_CANDIDATE", artifact_ref="candidate-1",
                artifact_version="v1", sha256="b" * 64, metadata={"source": "test"},
            )

    def test_checkpoint_key_conflict_is_rejected(self):
        run_id = self.create()["run_id"]
        self.runtime.queue(run_id)
        self.runtime.start(run_id)
        self.runtime.save_checkpoint(run_id, stage_key="PLAN", checkpoint_key="same", payload={"a": 1})
        with self.assertRaisesRegex(ValueError, "Checkpoint key conflict"):
            self.runtime.save_checkpoint(run_id, stage_key="PLAN", checkpoint_key="same", payload={"a": 2})

    def test_declared_planned_track_cannot_create_run(self):
        self.targets.register_track(
            "research.probe", track_id="future", track_type="FUTURE",
            display_name="Future Track", integration_status="PLANNED",
        )
        class FutureAdapter(CompositeProbeAdapter):
            adapter_id = "tests.future"
            def supports(self, target_id, track_id):
                return track_id == "future"
        self.runtime.register_adapter(FutureAdapter())
        with self.assertRaisesRegex(ValueError, "not executable"):
            self.runtime.create_run(
                target_id="research.probe", track_id="future",
                adapter_id="tests.future", adapter_version="1.0.0",
            )


if __name__ == "__main__":
    unittest.main()
