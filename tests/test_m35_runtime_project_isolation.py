"""M3.5.2 project-isolation regression tests for Evolution Runtime history."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from scholar_rsi.evolution.registry.service import EvolutionTargetRegistryService
from scholar_rsi.storage.database import Database
from scholar_rsi.storage.evolution_run_repository import EvolutionRunRepository
from scholar_rsi.storage.repositories import ProjectRepository


class M35RuntimeProjectIsolationTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.db = Database(Path(self.temp_dir.name) / "scholar_rsi.sqlite3")
        self.registry = EvolutionTargetRegistryService(self.db)
        self.registry.bootstrap_builtin_targets()
        projects = ProjectRepository(self.db)
        self.project_a = projects.create("M35 Project A")["id"]
        self.project_b = projects.create("M35 Project B")["id"]
        self.repository = EvolutionRunRepository(self.db)

        self.run_a = self._create_run(self.project_a, "a" * 64)
        self.run_b = self._create_run(self.project_b, "b" * 64)
        self.run_unassigned = self._create_run(None, "c" * 64)

        for run, value in (
            (self.run_a, 0.81),
            (self.run_b, 0.72),
            (self.run_unassigned, 0.63),
        ):
            self.repository.record_metric(
                run["run_id"],
                metric_key="semantic_f1",
                metric_value=value,
                role="CANDIDATE",
                metric_direction="HIGHER_BETTER",
                benchmark_id="critic-gold",
                benchmark_version="1",
                evaluator_id="mentor-holdout",
                evaluator_version="1",
                dataset_id="dataset-sha",
                dataset_version="abc123",
                sample_scope="sealed-holdout",
            )

    def _create_run(self, project_id, fingerprint):
        return self.repository.create_run(
            target_id="scholar.critic",
            track_id="prompt",
            adapter_id="scholar.p9.prompt",
            adapter_version="1.0.0",
            contract_version="evolution-runtime/1.0",
            execution_mode="COMPOSITE",
            project_id=project_id,
            session_id=None,
            idempotency_key="",
            request_fingerprint=fingerprint,
            input_payload={},
        )[0]

    def test_list_runs_filters_project_before_limit_and_supports_unassigned(self):
        self.assertEqual(
            {row["run_id"] for row in self.repository.list_runs(project_id=self.project_a)},
            {self.run_a["run_id"]},
        )
        self.assertEqual(
            {row["run_id"] for row in self.repository.list_runs(project_id=self.project_b)},
            {self.run_b["run_id"]},
        )
        self.assertEqual(
            {row["run_id"] for row in self.repository.list_runs(project_id=None)},
            {self.run_unassigned["run_id"]},
        )
        # Backward compatibility: callers that omit project_id retain global listing.
        self.assertEqual(len(self.repository.list_runs()), 3)

    def test_list_metrics_is_scoped_through_parent_run(self):
        values_a = self.repository.list_metrics(
            target_id="scholar.critic", project_id=self.project_a
        )
        values_b = self.repository.list_metrics(
            target_id="scholar.critic", project_id=self.project_b
        )
        values_unassigned = self.repository.list_metrics(
            target_id="scholar.critic", project_id=None
        )
        self.assertEqual([row["metric_value"] for row in values_a], [0.81])
        self.assertEqual([row["metric_value"] for row in values_b], [0.72])
        self.assertEqual([row["metric_value"] for row in values_unassigned], [0.63])

if __name__ == "__main__":
    unittest.main()
