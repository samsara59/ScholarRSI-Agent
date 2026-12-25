"""Plan storage, project scope and library upgrade tests."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from scholar_rsi.services.runtime import P2Runtime


class P6ExperimentServiceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.runtime = P2Runtime(
            self.root / "data" / "core" / "scholar_rsi.sqlite3",
            self.root / "data" / "core" / "backups",
        )
        self.project = self.runtime.create_project("P6 Experiment Test")
        self.service = self.runtime.experiments

    def tearDown(self):
        try:
            self.runtime.shutdown(backup=False)
        finally:
            self.temp.cleanup()

    def _protocol(self, **overrides):
        data = {
            "name": "P6 smoke experiment",
            "hypothesis": "The candidate method improves the primary metric.",
            "method": "Baseline comparison with three fixed seeds.",
            "dataset": "synthetic-v1",
            "code": "",
            "config": "",
            "target": "本地计算机",
            "command": "",
            "metrics": ["accuracy", "runtime_seconds"],
            "working_directory": str(self.root),
            "environment": {},
            "remote": {},
        }
        data.update(overrides)
        return self.service.create_protocol(self.project["id"], data)

    def test_p6_schema_is_additive_and_versioned(self):
        with self.runtime.database.read() as conn:
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            tables = {
                row["name"] for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )
            }
        self.assertEqual(version, 12)
        self.assertTrue({
            "experiment_protocols", "experiment_runs", "experiment_run_events",
            "experiment_results", "experiment_failures",
        }.issubset(tables))
        self.assertEqual(self.runtime.database.integrity_check()["ok"], True)

    def test_v4_to_v5_migration_preserves_existing_p2_p5_records(self):
        artifact = self.runtime.artifacts.create(
            artifact_type="p5_idea_candidate",
            title="Keep P5 record",
            payload={"title": "Keep P5 record", "status": "DRAFT"},
            project_id=self.project["id"],
            status="DRAFT",
        )
        with self.runtime.database.transaction() as conn:
            for table in (
                "experiment_failures", "experiment_results", "experiment_run_events",
                "experiment_runs", "experiment_protocols",
            ):
                conn.execute(f"DROP TABLE IF EXISTS {table}")
            conn.execute("DELETE FROM schema_migrations WHERE version=5")
            conn.execute("PRAGMA user_version=4")

        from scholar_rsi.storage.database import Database
        upgraded = Database(self.runtime.database.path)
        with upgraded.read() as conn:
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            p5_row = conn.execute(
                "SELECT id FROM artifacts WHERE id=?", (artifact["id"],)
            ).fetchone()
            p6_tables = {
                row["name"] for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )
            }
        self.assertEqual(version, 12)
        self.assertIsNotNone(p5_row)
        self.assertIn("experiment_runs", p6_tables)
        self.assertTrue(upgraded.integrity_check()["ok"])

    def test_protocol_is_persisted_and_legacy_artifact_is_mirrored(self):
        protocol = self._protocol()
        self.assertEqual(protocol["protocol"]["name"], "P6 smoke experiment")
        self.assertEqual(len(protocol["protocol_hash"]), 64)
        artifacts = self.runtime.list_artifacts(
            "experiment_plan", project_id=self.project["id"]
        )
        self.assertEqual(len(artifacts), 1)
        self.assertEqual(artifacts[0]["status"], "PLANNED_NOT_EXECUTED")
        self.assertEqual(
            len(self.service.list_protocols(self.project["id"])), 1
        )

    def test_sensitive_environment_values_are_not_persisted_in_protocol(self):
        protocol = self._protocol(environment={
            "CUDA_VISIBLE_DEVICES": "1",
            "WANDB_API_KEY": "do-not-store-this",
        })
        self.assertNotIn("environment", protocol["protocol"])
        with self.runtime.database.read() as conn:
            row = conn.execute(
                "SELECT protocol_json FROM experiment_protocols WHERE id=?",
                (protocol["id"],),
            ).fetchone()
        self.assertNotIn("do-not-store-this", row["protocol_json"])

    def test_legacy_p1_plan_is_migrated_without_deleting_artifact(self):
        artifact = self.runtime.artifacts.create(
            artifact_type="experiment_plan",
            title="Legacy P1 plan",
            payload={
                "name": "Legacy P1 plan",
                "hypothesis": "Old hypothesis",
                "method": "Old method",
                "target": "本地计算机",
                "command": "",
            },
            project_id=self.project["id"],
            status="PLANNED_NOT_EXECUTED",
        )
        migrated = self.service.migrate_legacy_plans()
        protocols = self.service.list_protocols(self.project["id"])
        self.assertGreaterEqual(migrated, 1)
        self.assertTrue(any(item["artifact_id"] == artifact["id"] for item in protocols))
        self.assertIsNotNone(self.runtime.artifacts.get(artifact["id"]))

    def test_project_data_isolation(self):
        self._protocol()
        other = self.runtime.create_project("P6 Other Project", activate=False)
        self.assertEqual(len(self.service.list_protocols(other["id"])), 0)
        self.assertEqual(len(self.service.list_protocols(self.project["id"])), 1)
