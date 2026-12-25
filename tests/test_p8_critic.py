from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from scholar_rsi.services.critic_service import CriticService
from scholar_rsi.services.runtime import P2Runtime
from scholar_rsi.storage.database import Database
from scholar_rsi.storage.manuscript_repository import ManuscriptRepository
from scholar_rsi.storage.repositories import ArtifactRepository, ProjectRepository


class FakeCriticClient:
    def __init__(self, payload=None):
        self.payload = payload or {
            "overall_score": 82,
            "dimensions": {
                "logic": 80, "novelty": 81, "evidence": 70,
                "methodology": 90, "writing": 89,
            },
            "summary": "主要问题是关键主张缺少可核验的证据。",
            "findings": [
                {
                    "paragraph_index": 1,
                    "quote": "unsupported claim",
                    "category": "EVIDENCE",
                    "severity": "HIGH",
                    "rationale": "该段提出主张，但没有给出支持证据。",
                    "recommendation": "补充可核验的文献或实验结果。",
                    "confidence": 0.95,
                    "evidence": [],
                },
                {
                    "paragraph_index": 2,
                    "quote": "fabricated quote not in source",
                    "category": "LOGIC",
                    "severity": "MEDIUM",
                    "rationale": "该引用不在原文中。",
                    "recommendation": "重新核对原文。",
                    "confidence": 0.8,
                    "evidence": [],
                },
            ],
        }

    def complete(self, *, system, prompt, model):
        return json.dumps(self.payload, ensure_ascii=False)


class P8CriticTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.database_path = self.root / "scholar_rsi.sqlite3"
        self.database = Database(self.database_path)
        self.projects = ProjectRepository(self.database)
        self.artifacts = ArtifactRepository(self.database)
        self.project = self.projects.create("P8 project")
        self.other_project = self.projects.create("Other project")
        self.manuscripts = ManuscriptRepository(self.database)
        self.manuscript = self.manuscripts.create_manuscript(
            project_id=self.project["id"],
            title="P8 test manuscript",
            document_type="JOURNAL_ARTICLE",
            sections=[{"key": "introduction", "title": "Introduction"}],
        )
        self.manuscripts.save_section_version(
            manuscript_id=self.manuscript["id"],
            section_key="introduction",
            content=(
                "The method improves performance based on an unsupported claim.\n\n"
                "The second paragraph describes the experimental protocol."
            ),
            expected_version=0,
            source_type="HUMAN",
            change_reason="Initial manuscript draft",
        )
        self.service = CriticService(self.database, self.manuscripts)

    def tearDown(self):
        self.temp.cleanup()

    def test_p8_service_is_registered_on_existing_runtime_and_same_database(self):
        runtime = P2Runtime(
            self.root / "runtime.sqlite3",
            self.root / "runtime_backups",
        )
        try:
            self.assertIsInstance(runtime.critic, CriticService)
            self.assertEqual(runtime.critic.database.path, runtime.database.path)
            health = runtime.health_report()
            for table in ("experience_records", "agent_execution_traces", "critic_reviews"):
                self.assertIn(table, health["counts"])
        finally:
            runtime.shutdown()

    def test_schema_v7_additive_migration_and_idempotency(self):
        with self.database.read() as conn:
            self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], 12)
            tables = {
                row[0] for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )
            }
        expected = {
            "mentor_annotations", "critic_reviews", "critic_findings", "revision_tasks",
            "manuscript_score_snapshots", "feedback_dataset_examples", "experience_records",
            "agent_execution_traces", "evolution_candidates", "evolution_evaluations",
            "system_release_versions",
        }
        self.assertTrue(expected.issubset(tables))
        old_artifact = self.artifacts.create(
            artifact_type="p7_regression_probe", title="preserve me",
            payload={"value": 1}, project_id=self.project["id"],
        )
        # Simulate an existing v6 installation, retaining all P1-P7 data.
        with self.database.transaction() as conn:
            for table in (
                "evolution_evaluations", "evolution_candidates", "system_release_versions",
                "agent_execution_traces", "experience_records", "feedback_dataset_examples",
                "manuscript_score_snapshots", "revision_tasks", "critic_findings",
                "critic_reviews", "mentor_annotations",
            ):
                conn.execute(f"DROP TABLE IF EXISTS {table}")
            conn.execute("DELETE FROM schema_migrations WHERE version=7")
            conn.execute("PRAGMA user_version=6")
        upgraded = Database(self.database_path)
        with upgraded.read() as conn:
            self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], 12)
            self.assertIsNotNone(conn.execute("SELECT id FROM artifacts WHERE id=?", (old_artifact["id"],)).fetchone())
        Database(self.database_path)
        self.assertTrue(upgraded.integrity_check()["ok"])

    def test_manual_annotation_persists_and_enforces_project_isolation(self):
        annotation = self.service.add_manual_annotation(
            project_id=self.project["id"], manuscript_id=self.manuscript["id"],
            section_key="introduction", quote="unsupported claim",
            comment="Please provide verifiable evidence.", category="EVIDENCE",
            requested_action="Add a source.",
        )
        self.assertEqual(annotation["project_id"], self.project["id"])
        self.assertEqual(len(self.service.list_annotations(self.project["id"], self.manuscript["id"])), 1)
        with self.assertRaises(ValueError):
            self.service.add_manual_annotation(
                project_id=self.other_project["id"], manuscript_id=self.manuscript["id"],
                comment="Cross-project write must fail.",
            )

    def test_mentor_annotation_can_be_converted_to_revision_task(self):
        annotation = self.service.add_manual_annotation(
            project_id=self.project["id"], manuscript_id=self.manuscript["id"],
            section_key="introduction", quote="unsupported claim",
            comment="Please justify this claim.", category="EVIDENCE",
            requested_action="Add a verifiable source.", version_no=1,
        )
        task = self.service.create_revision_task_from_annotation(annotation["id"])
        self.assertEqual(task["annotation_id"], annotation["id"])
        self.assertEqual(task["status"], "PROPOSED")
        self.assertEqual(task["priority"], "HIGH")

    def test_json_annotation_import_keeps_source_hash_and_provenance(self):
        source = self.root / "mentor_comments.json"
        source.write_text(json.dumps({
            "annotations": [
                {"quote": "unsupported claim", "comment": "Add a citation.",
                 "category": "EVIDENCE", "requested_action": "Add a primary source.",
                 "paragraph_index": 1}
            ]
        }, ensure_ascii=False), encoding="utf-8")
        result = self.service.import_annotation_file(
            source, project_id=self.project["id"], manuscript_id=self.manuscript["id"],
            section_key="introduction", version_no=1,
        )
        self.assertEqual(result["imported_count"], 1)
        annotation = result["annotations"][0]
        self.assertEqual(annotation["source_type"], "JSON")
        self.assertEqual(len(annotation["source_sha256"]), 64)
        self.assertEqual(annotation["provenance"]["source_file"], source.name)

    def test_critic_grounding_rejects_unverifiable_quotes_and_creates_proposed_task(self):
        review = self.service.critique_section(
            self.manuscript["id"], "introduction", chat_client=FakeCriticClient()
        )
        self.assertEqual(review["status"], "PENDING_REVIEW")
        self.assertEqual(review["overall_score"], 82)
        findings = review["findings"]
        self.assertEqual(findings[0]["grounding_status"], "GROUNDED")
        self.assertEqual(findings[1]["grounding_status"], "FAILED")
        tasks = self.service.list_revision_tasks(self.project["id"], self.manuscript["id"])
        self.assertEqual(len(tasks), 1)
        self.assertEqual(tasks[0]["status"], "PROPOSED")
        self.assertEqual(tasks[0]["priority"], "HIGH")
        traces = self.service.repository.list_traces(self.project["id"], stage="P8")
        self.assertTrue(any(item["status"] == "COMPLETED" for item in traces))
        self.service.approve_review(review["id"], reviewer_note="Grounded findings accepted.")
        approved_experiences = self.service.list_experiences(
            self.project["id"], experience_type="CRITIC_REVIEW"
        )
        self.assertEqual(approved_experiences[0]["quality_status"], "APPROVED")

    def test_revision_is_append_only_and_creates_pending_feedback_example(self):
        self.service.critique_section(
            self.manuscript["id"], "introduction", chat_client=FakeCriticClient()
        )
        task = self.service.list_revision_tasks(self.project["id"], self.manuscript["id"])[0]
        result = self.service.resolve_revision_task(
            task["id"],
            resolution_note="Added a verifiable primary source.",
            revised_content=(
                "The method improves performance, supported by a verified primary source.\n\n"
                "The second paragraph describes the experimental protocol."
            ),
        )
        self.assertEqual(result["task"]["status"], "RESOLVED")
        self.assertEqual(result["saved_version"]["section_version_no"], 2)
        self.assertEqual(result["feedback_example"]["quality_status"], "PENDING")
        versions = self.manuscripts.list_manuscript_versions(self.manuscript["id"])
        self.assertEqual(sorted(item["version_no"] for item in versions), [1, 2])
        experiences_before_retry = len(self.service.list_experiences(self.project["id"]))
        retry = self.service.resolve_revision_task(
            task["id"], resolution_note="Retry after successful write.",
            revised_content=(
                "The method improves performance, supported by a verified primary source.\n\n"
                "The second paragraph describes the experimental protocol."
            ),
        )
        experiences_after_retry = len(self.service.list_experiences(self.project["id"]))
        self.assertEqual(experiences_after_retry, experiences_before_retry)
        self.assertEqual(retry["saved_version"]["section_version_no"], 2)
        self.assertTrue(retry["saved_version"]["idempotent_reuse"])
        self.assertEqual(len(self.manuscripts.list_manuscript_versions(self.manuscript["id"])), 2)
        example = self.service.review_feedback_example(
            result["feedback_example"]["id"], approve=True, reviewer="human-reviewer"
        )
        self.assertEqual(example["quality_status"], "APPROVED")
        exported = self.service.export_feedback_jsonl(self.project["id"], approved_only=True)
        self.assertIn('"target"', exported)

    def test_revision_task_rejects_unmapped_generated_citation_markers(self):
        self.service.critique_section(
            self.manuscript["id"], "introduction", chat_client=FakeCriticClient()
        )
        task = self.service.list_revision_tasks(self.project["id"], self.manuscript["id"])[0]
        with self.assertRaisesRegex(ValueError, "未映射或未核验"):
            self.service.resolve_revision_task(
                task["id"], resolution_note="Citation mapping missing.",
                revised_content="The method improves performance [S1].",
            )

    def test_version_comparison_and_historical_scoring(self):
        self.manuscripts.save_section_version(
            manuscript_id=self.manuscript["id"], section_key="introduction",
            content="The method improves performance with evidence.\n\nThe second paragraph describes the experimental protocol.",
            expected_version=1, source_type="HUMAN", change_reason="Revision",
        )
        comparison = self.service.compare_section_versions(
            self.manuscript["id"], "introduction", 1, 2
        )
        self.assertLess(comparison["similarity"], 1.0)
        score = self.service.score_manuscript_version(
            self.manuscript["id"], 2, chat_client=FakeCriticClient()
        )
        self.assertEqual(score["overall_score"], 82)
        history = self.service.list_scores(self.project["id"], self.manuscript["id"])
        self.assertEqual(len(history), 1)
        self.assertEqual(history[0]["version_no"], 2)

    def test_experience_is_project_scoped_until_human_global_approval(self):
        record = self.service.repository.record_experience(
            project_id=self.project["id"], stage="P8", agent_name="MentorCritic",
            experience_type="REVISION_PATTERN", title="Evidence first",
            lesson="Claims need traceable evidence.", confidence=0.9,
        )
        self.assertEqual(len(self.service.list_experiences(self.other_project["id"])), 0)
        self.service.repository.review_experience(
            record["id"], status="APPROVED", reviewer="human", share_globally=True,
        )
        cross_project = self.service.list_experiences(self.other_project["id"])
        self.assertEqual(len(cross_project), 1)
        self.assertEqual(cross_project[0]["sharing_scope"], "GLOBAL_APPROVED")

    def test_evolution_candidate_requires_recorded_evaluation(self):
        candidate = self.service.repository.register_evolution_candidate(
            project_id=self.project["id"], candidate_type="PROMPT",
            target_key="mentor_critic.system_prompt", baseline_version="v1",
            candidate_version="v2", change={"add": "quote grounding"},
            rationale="Reduce unsupported findings.",
        )
        evaluation = self.service.repository.evaluate_evolution_candidate(
            candidate["id"], evaluator="frozen_holdout", suite_name="critic_holdout_v1",
            baseline_metrics={"grounded_rate": 0.72},
            candidate_metrics={"grounded_rate": 0.91}, decision="PASS",
            evidence=[{"case_count": 100}],
        )
        self.assertEqual(evaluation["decision"], "PASS")
        with self.database.read() as conn:
            status = conn.execute(
                "SELECT status FROM evolution_candidates WHERE id=?", (candidate["id"],)
            ).fetchone()[0]
        self.assertEqual(status, "APPROVED")

    def test_review_from_workspace_is_scoped_to_original_section(self):
        from scholar_rsi.application.workbench import Workbench
        root = Path(__file__).resolve().parents[1]
        runtime = P2Runtime(self.database_path)
        try:
            w = Workbench(runtime, root)
            doc = w.detail(self.manuscript["id"], "introduction")
            args = dict(id=self.manuscript["id"], key="introduction",
                        version=doc["paper"]["current_version_no"], comment="请提供证据")
            with self.assertRaises(ValueError):
                w.dispatch("review", dict(**args, quote="invented quote"))
            row = w.dispatch("review", dict(**args, quote="unsupported claim"))
            saved = next(x for x in w.overview()["reviews"] if x["id"] == row["id"])
            self.assertEqual(saved["section_key"], "introduction")
            self.assertEqual(saved["status"], "CONFIRMED")
        finally:
            runtime.shutdown(backup=False)


if __name__ == "__main__":
    unittest.main(verbosity=2)
