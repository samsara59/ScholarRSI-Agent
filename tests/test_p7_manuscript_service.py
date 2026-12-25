import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"

if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from scholar_rsi.services.runtime import P2Runtime
from scholar_rsi.services.manuscript_service import ManuscriptService
from scholar_rsi.storage.manuscript_repository import (
    ConcurrentManuscriptUpdate,
)


class FakeRAG:

    def search(self, query, **kwargs):
        return {
            "requested_mode": "keyword",
            "actual_mode": "keyword",
            "warnings": [],
            "result_count": 1,
            "results": [{
                "citation_id": "S1",
                "id": "chunk-1",
                "source_id": "source-12345678",
                "parse_run_id": "parse-1",
                "section_id": "section-1",
                "source_title": "Test paper",
                "source_doi": "10.1000/test",
                "heading": "Methods",
                "page_start": 2,
                "page_end": 3,
                "content": "A testable research method.",
                "locator": {"page": 2},
            }],
        }


class FakeChat:

    def complete(self, *, system, prompt, model):
        return json.dumps({
            "draft": "Prior work reports a method [S1].",
            "unsupported_claims": [],
            "notes": [],
        })


class P7ManuscriptTests(unittest.TestCase):

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)

        self.runtime = P2Runtime(
            root / "data" / "core" / "scholar_rsi.sqlite3",
            root / "data" / "core" / "backups",
        )

        self.project = self.runtime.create_project("P7 Test")
        self.service = self.runtime.manuscripts

    def tearDown(self):
        try:
            self.runtime.shutdown()
        finally:
            self.temp.cleanup()

    def create_manuscript(self):
        return self.service.create_manuscript(
            project_id=self.project["id"],
            title="Test manuscript",
            document_type="JOURNAL_ARTICLE",
            sections=[
                {
                    "key": "introduction",
                    "title": "Introduction",
                }
            ],
        )

    def test_create_save_and_export(self):
        manuscript = self.create_manuscript()

        result = self.service.save_section_version(
            manuscript["id"],
            "introduction",
            "First version.",
            expected_version=0,
        )

        self.assertEqual(result["section_version_no"], 1)

        versions = self.service.list_section_versions(
            manuscript["id"],
            "introduction",
        )

        self.assertEqual(
            [x["version_no"] for x in versions],
            [1],
        )

        exported = self.service.export_markdown(manuscript["id"])

        self.assertIn("# Test manuscript", exported)
        self.assertIn("First version.", exported)

    def test_stale_version_rejected(self):
        manuscript = self.create_manuscript()

        self.service.save_section_version(
            manuscript["id"],
            "introduction",
            "V1",
            expected_version=0,
        )

        with self.assertRaises(ConcurrentManuscriptUpdate):
            self.service.save_section_version(
                manuscript["id"],
                "introduction",
                "Stale V2",
                expected_version=0,
            )

    def test_generate_draft(self):
        manuscript = self.create_manuscript()

        service = ManuscriptService(
            self.runtime.database,
            self.runtime.literature.repository,
            FakeRAG(),
        )

        result = service.generate_section_draft(
            manuscript["id"],
            "introduction",
            "Write a concise introduction.",
            retrieval_mode="keyword",
            chat_client=FakeChat(),
        )

        self.assertIn("[S1]", result["draft"])
        self.assertEqual(result["used_citations"], ["S1"])
        self.assertEqual(result["invalid_citations"], [])
        self.assertEqual(
            result["evidence_items"][0]["chunk_id"],
            "chunk-1",
        )

    def test_compare_section_versions_reports_similarity_and_line_changes(self):
        manuscript = self.create_manuscript()
        first = self.service.save_section_version(
            manuscript["id"], "introduction", "Line one.\nLine two.",
            expected_version=0,
        )
        self.service.save_section_version(
            manuscript["id"], "introduction", "Line one.\nLine three.\nLine four.",
            expected_version=first["section_version_no"],
        )
        comparison = self.service.compare_section_versions(
            manuscript["id"], "introduction", 1, 2,
        )
        self.assertGreater(comparison["similarity"], 0)
        self.assertEqual(comparison["added_lines"], 2)
        self.assertEqual(comparison["removed_lines"], 1)
        self.assertIn("Line three.", comparison["diff"])
        manuscript_comparison = self.service.compare_manuscript_versions(
            manuscript["id"], 1, 2,
        )
        self.assertEqual(manuscript_comparison["changed_section_count"], 1)
        self.assertEqual(manuscript_comparison["sections"][0]["section_key"], "introduction")

    def test_strict_citation_save_rejects_unmapped_markers(self):
        manuscript = self.create_manuscript()
        with self.assertRaisesRegex(ValueError, "无法映射"):
            self.service.save_section_version(
                manuscript["id"], "introduction", "Unsupported claim [S9].",
                expected_version=0, evidence_items=[], strict_citations=True,
            )

    def test_citation_audit_blocks_unverified_markers(self):
        manuscript = self.create_manuscript()
        self.service.save_section_version(
            manuscript["id"], "introduction", "Claim [UNVERIFIED_CITATION].",
            expected_version=0,
        )
        report = self.service.audit_citations(manuscript["id"])
        self.assertEqual(report["status"], "BLOCK")
        self.assertEqual(report["findings"][0]["unverified_marker_count"], 1)

    def test_real_p4_evidence_is_persisted_and_retrievable_from_p7(self):
        source_file = Path(self.temp.name) / "coronary_temporal_segmentation.md"
        source_file.write_text(
            "# Coronary artery temporal segmentation\n\n"
            "## Temporal consistency\n\n"
            "Coronary artery temporal segmentation in X-ray angiography requires "
            "temporal consistency across adjacent frames. A sequence-level model "
            "can use evidence from neighboring frames to reduce unstable vessel masks.\n",
            encoding="utf-8",
        )
        source = self.runtime.literature.import_file(
            source_file, self.project["id"], title="Coronary artery temporal segmentation",
        )
        self.runtime.literature.parse_source(source["id"])
        indexed = self.runtime.rag.index_source(source["id"])
        self.assertGreater(indexed["chunk_count"], 0)

        manuscript = self.service.create_manuscript(
            project_id=self.project["id"], title="Coronary artery temporal segmentation study",
            document_type="JOURNAL_ARTICLE",
            sections=[{"key": "introduction", "title": "Introduction"}],
        )
        generated = self.service.generate_section_draft(
            manuscript["id"], "introduction",
            "Discuss coronary artery temporal segmentation and temporal consistency.",
            retrieval_mode="keyword", chat_client=FakeChat(),
        )
        saved = self.service.save_section_version(
            manuscript["id"], "introduction", generated["draft"],
            expected_version=0, evidence_items=generated["evidence_items"],
            strict_citations=True,
        )
        provenance = self.service.get_citation_provenance(manuscript["id"], "introduction")
        audit = self.service.audit_citations(manuscript["id"])
        self.assertEqual(saved["linked_evidence_count"], 1)
        self.assertEqual(len(provenance), 1)
        self.assertEqual(provenance[0]["source_id"], source["id"])
        self.assertEqual(provenance[0]["parse_status"], "PARSED")
        self.assertEqual(audit["status"], "PASS")

    def test_p8_revision_task_generates_then_commits_human_confirmed_revision(self):
        manuscript = self.create_manuscript()
        first = self.service.save_section_version(
            manuscript["id"], "introduction", "Original paragraph with a weak claim.",
            expected_version=0,
        )
        section = self.service.get_manuscript(manuscript["id"])["sections"][0]
        task = self.runtime.critic.repository.create_revision_task(
            project_id=self.project["id"], manuscript_id=manuscript["id"],
            section_id=section["id"], section_key="introduction",
            title="Clarify the evidence", description="Clarify the claim and explain its evidence.",
            priority="HIGH", source_version_no=first["section_version_no"], status="PROPOSED",
        )
        self.service.rag = FakeRAG()
        result = self.service.generate_revision_for_task(
            task["id"], generation_options={
                "retrieval_mode": "keyword", "chat_client": FakeChat(),
            },
        )
        self.assertEqual(result["revision_task"]["status"], "IN_PROGRESS")
        self.assertEqual(result["draft"], "Prior work reports a method [S1].")

        # The fake retrieval evidence is intentionally not persisted in this
        # test; the human-approved revision contains no unresolved [S#] token.
        revised = "The revised paragraph states a narrower, evidence-aware claim."
        completed = self.service.complete_revision_task(
            task["id"], revised,
            expected_section_version_no=result["revision_task"]["source_section_version_no"],
            evidence_items=[],
            resolution_note="Human checked the final wording.",
        )
        self.assertEqual(completed["task"]["status"], "RESOLVED")
        self.assertEqual(completed["saved_version"]["section_version_no"], 2)
        self.assertEqual(completed["feedback_example"]["source_type"], "REVISION_TASK")

        repeated = self.service.complete_revision_task(
            task["id"], revised, resolution_note="Retry after UI refresh.",
        )
        self.assertTrue(repeated["idempotent_reuse"])

    def test_revision_completion_rejects_stale_generated_draft(self):
        manuscript = self.create_manuscript()
        first = self.service.save_section_version(
            manuscript["id"], "introduction", "Original paragraph.", expected_version=0,
        )
        section = self.service.get_manuscript(manuscript["id"])["sections"][0]
        task = self.runtime.critic.repository.create_revision_task(
            project_id=self.project["id"], manuscript_id=manuscript["id"],
            section_id=section["id"], section_key="introduction",
            title="Revise", description="Improve the paragraph.",
            source_version_no=first["section_version_no"], status="IN_PROGRESS",
        )
        self.service.save_section_version(
            manuscript["id"], "introduction", "Concurrent human update.", expected_version=1,
        )
        with self.assertRaises(ConcurrentManuscriptUpdate):
            self.service.complete_revision_task(
                task["id"], "Stale AI revision.", expected_section_version_no=1,
            )


if __name__ == "__main__":
    unittest.main(verbosity=2)