"""P3 Literature Factory acceptance tests against the P2 SQLite database."""

import base64
import hashlib
import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from scholar_rsi.services.runtime import P2Runtime
from scholar_rsi.services.literature_service import LiteratureService
from scholar_rsi.storage.database import Database


class FakeLLM:
    def complete(self, *, system, prompt, model):
        payload = json.loads(prompt)
        section = next(
            (x for x in payload["sections"] if x["text"].strip()),
            None,
        )
        if not section:
            return json.dumps({"candidates": []})
        quote = section["text"].split(".")[0].strip()
        if not quote:
            quote = section["text"][:60]
        result = {
            "candidates": [{
                "candidate_type": "METHOD",
                "title": "方法机制候选",
                "statement": "模型根据论文原文描述的方法机制进行学习。",
                "explanation": "该内容仍需研究者结合全文审核。",
                "confidence": 0.82,
                "evidence": [{
                    "section_index": section["section_index"],
                    "quote": quote,
                }],
            }]
        }
        return json.dumps(result, ensure_ascii=False)


class FakeGitHubService(LiteratureService):
    @staticmethod
    def _github_request(url, token=None, timeout=25):
        if url.endswith("/readme"):
            content = (
                "# Demo Repository\n\n"
                "This repository implements a reproducible temporal model.\n\n"
                "## Installation\n\n"
                "Install the package and run the training script.\n"
            )
            return {
                "encoding": "base64",
                "content": base64.b64encode(content.encode("utf-8")).decode("ascii"),
            }
        if "/git/trees/" in url:
            return {
                "truncated": False,
                "tree": [
                    {"path": "README.md", "type": "blob", "size": 200, "sha": "abc"},
                    {"path": "src", "type": "tree", "sha": "def"},
                    {"path": "src/model.py", "type": "blob", "size": 1000, "sha": "ghi"},
                ],
            }
        return {
            "id": 123,
            "full_name": "example/demo",
            "html_url": "https://github.com/example/demo",
            "description": "A demo research repository",
            "default_branch": "main",
            "stargazers_count": 17,
            "forks_count": 3,
            "license": {"spdx_id": "MIT"},
            "topics": ["research", "temporal-model"],
            "language": "Python",
            "created_at": "2025-01-01T00:00:00Z",
            "updated_at": "2026-01-01T00:00:00Z",
            "pushed_at": "2026-01-01T00:00:00Z",
            "open_issues_count": 2,
            "archived": False,
        }


class P3LiteratureTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.db_path = self.root / "data" / "core" / "scholar_rsi.sqlite3"
        self.backup_dir = self.root / "data" / "core" / "backups"
        self.runtime = P2Runtime(self.db_path, self.backup_dir)
        self.project = self.runtime.create_project("P3 Literature Test")
        self.service = self.runtime.literature

    def tearDown(self):
        try:
            self.runtime.shutdown()
        finally:
            self.temp.cleanup()

    def make_pdf(self, path: Path):
        import fitz
        doc = fitz.open()
        page = doc.new_page()
        page.insert_text((72, 65), "Steered Flow Matching for Temporal Segmentation", fontsize=18)
        page.insert_text((72, 105), "Abstract", fontsize=14)
        page.insert_text((72, 125), "We study temporal segmentation and distribution evolution.", fontsize=10)
        page.insert_text((72, 165), "1 Introduction", fontsize=14)
        page.insert_text((72, 185), "Temporal segmentation is challenging under large appearance changes.", fontsize=10)
        page.insert_text((72, 225), "2 Method", fontsize=14)
        page.insert_text((72, 245), "Our method learns a shared distribution evolution.", fontsize=10)
        page.insert_text((72, 285), "References", fontsize=14)
        page.insert_text((72, 305), "[1] Doe, A. 2024. Example paper. https://doi.org/10.1234/example.2024", fontsize=9)
        page.add_text_annot((72, 350), "Clarify the evidence for this claim.")
        doc.set_metadata({"title": "Steered Flow Matching", "author": "A. Researcher"})
        doc.save(path)
        doc.close()

    def test_database_v2_migration_preserves_p2_records(self):
        self.runtime.add_memory(
            scope="PROJECT", title="Existing P2 memory",
            content="This record must survive P3 migration.",
        )
        with self.runtime.database.transaction() as conn:
            conn.execute("PRAGMA user_version=1")
            conn.execute("DROP TABLE IF EXISTS literature_sources")
            conn.execute("DROP TABLE IF EXISTS literature_assets")
            conn.execute("DROP TABLE IF EXISTS literature_source_assets")
            conn.execute("DROP TABLE IF EXISTS literature_parse_runs")
            conn.execute("DROP TABLE IF EXISTS literature_sections")
            conn.execute("DROP TABLE IF EXISTS literature_annotations")
            conn.execute("DROP TABLE IF EXISTS literature_references")
            conn.execute("DROP TABLE IF EXISTS knowledge_evidence")
            conn.execute("DROP TABLE IF EXISTS knowledge_items")
            conn.execute("DROP TABLE IF EXISTS knowledge_candidates")
            conn.execute("DROP TABLE IF EXISTS code_repositories")
        migrated = Database(self.db_path)
        with migrated.read() as conn:
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            memory = conn.execute(
                "SELECT content FROM memory_items WHERE title='Existing P2 memory'"
            ).fetchone()
            tables = {
                row[0] for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )
            }
        self.assertEqual(version, 12)
        self.assertIsNotNone(memory)
        self.assertIn("knowledge_candidates", tables)
        self.assertIn("knowledge_items", tables)
        self.assertIn("knowledge_evidence", tables)
        self.assertIn("code_repositories", tables)
        self.assertIn("retrieval_index_runs", tables)
        self.assertIn("literature_chunks", tables)
        self.assertIn("retrieval_embeddings", tables)

    def test_pdf_import_deduplicates_by_hash_and_reuses_global_asset(self):
        pdf = self.root / "paper.pdf"
        self.make_pdf(pdf)
        first = self.service.import_file(pdf, self.project["id"])
        duplicate = self.service.import_file(pdf, self.project["id"])
        second_project = self.runtime.create_project("Second project")
        cross_project = self.service.import_file(pdf, second_project["id"])

        self.assertTrue(first["created"])
        self.assertTrue(first["copied"])
        self.assertFalse(duplicate["created"])
        self.assertEqual(first["id"], duplicate["id"])
        self.assertTrue(cross_project["created"])
        self.assertNotEqual(first["id"], cross_project["id"])
        self.assertEqual(first["asset_id"], cross_project["asset_id"])
        self.assertEqual(first["sha256"], hashlib.sha256(pdf.read_bytes()).hexdigest())
        self.assertTrue((self.root / first["relative_path"]).is_file())

    def test_review_folder_import_is_marked_as_annotation_document_candidate(self):
        import fitz
        review_dir = self.root / "修改意见"
        review_dir.mkdir()
        path = review_dir / "sample_method_comments.pdf"
        doc = fitz.open()
        page = doc.new_page()
        page.insert_text((72, 65), "Revision comments for the proposed method", fontsize=14)
        doc.save(path)
        doc.close()

        source = self.service.import_file(path, self.project["id"])
        stored = self.service.repository.get_source(source["id"])
        self.assertEqual(
            stored["metadata"].get("document_role_candidate"),
            "ANNOTATION_OR_REVIEW_DOCUMENT",
        )
        self.assertEqual(
            stored["metadata"].get("target_manuscript_link_status"),
            "UNLINKED_PENDING_HUMAN_ASSOCIATION",
        )

    def test_same_binary_keeps_project_specific_parser_extension(self):
        content = "# Abstract\n\nA structured markdown section.\n"
        txt = self.root / "source.txt"
        md = self.root / "source.md"
        txt.write_text(content, encoding="utf-8")
        md.write_text(content, encoding="utf-8")
        first = self.service.import_file(txt, self.project["id"])
        second_project = self.runtime.create_project("Markdown project")
        second = self.service.import_file(md, second_project["id"])
        self.assertEqual(first["asset_id"], second["asset_id"])
        stored = self.service.repository.get_source(second["id"])
        self.assertEqual(stored["extension"], ".md")
        self.service.parse_source(second["id"])
        sections = self.service.list_sections(second["id"])
        self.assertEqual(sections[0]["heading"], "Abstract")

    def test_pdf_parse_extracts_sections_references_and_annotations(self):
        pdf = self.root / "annotated.pdf"
        self.make_pdf(pdf)
        source = self.service.import_file(pdf, self.project["id"])
        parsed = self.service.parse_source(source["id"])

        sections = self.service.list_sections(source["id"])
        references = self.service.repository.list_references(source["id"])
        annotations = self.service.list_annotations(source["id"])
        kinds = {item["section_type"] for item in sections}

        self.assertEqual(parsed["status"], "PARSED")
        self.assertIn("INTRODUCTION", kinds)
        self.assertIn("METHOD", kinds)
        self.assertGreaterEqual(len(references), 1)
        self.assertEqual(references[0]["doi"], "10.1234/example.2024")
        self.assertGreaterEqual(len(annotations), 1)
        self.assertIn("Clarify", annotations[0]["comment_text"])

    def test_pdf_numeric_metadata_title_is_rejected_and_front_page_title_is_used(self):
        import fitz
        path = self.root / "review_notes.pdf"
        doc = fitz.open()
        page = doc.new_page()
        page.insert_text((72, 65), "A Reliable Temporal Segmentation Framework", fontsize=18)
        page.insert_text((72, 110), "Abstract", fontsize=14)
        page.insert_text((72, 135), "We study temporal segmentation.", fontsize=10)
        doc.set_metadata({"title": "1"})
        doc.save(path)
        doc.close()

        source = self.service.import_file(path, self.project["id"])
        self.service.parse_source(source["id"])
        stored = self.service.repository.get_source(source["id"])

        self.assertEqual(stored["title"], "A Reliable Temporal Segmentation Framework")
        self.assertFalse(stored["metadata"].get("title_is_fallback", True))
        self.assertEqual(stored["metadata"].get("title_source"), "FIRST_PAGE_HEURISTIC")

    def test_pdf_publication_year_is_not_guessed_from_reference_years(self):
        import fitz
        path = self.root / "revision_notes.pdf"
        doc = fitz.open()
        page = doc.new_page()
        page.insert_text((72, 65), "Research Revision Notes for Temporal Learning", fontsize=16)
        page.insert_text((72, 110), "References", fontsize=14)
        page.insert_text((72, 135), "Doe et al. 2014. An earlier paper.", fontsize=10)
        doc.set_metadata({"title": "1"})
        doc.save(path)
        doc.close()

        source = self.service.import_file(path, self.project["id"])
        self.service.parse_source(source["id"])
        stored = self.service.repository.get_source(source["id"])

        self.assertIsNone(stored["publication_year"])
        self.assertIn(2014, stored["metadata"].get("publication_year_candidates", []))

    def test_pdf_highlight_anchor_context_contains_surrounding_page_text(self):
        import fitz
        path = self.root / "highlighted.pdf"
        doc = fitz.open()
        page = doc.new_page()
        page.insert_text((72, 65), "The prior sentence introduces the central problem.", fontsize=11)
        page.insert_text((72, 95), "The selected sentence is the exact evidence under review.", fontsize=11)
        page.insert_text((72, 125), "The following sentence explains its methodological implication.", fontsize=11)
        rects = page.search_for("The selected sentence is the exact evidence under review.")
        self.assertTrue(rects)
        annotation = page.add_highlight_annot(rects)
        annotation.set_info(content="Explain why this claim follows.", title="Reviewer")
        doc.set_metadata({"title": "1"})
        doc.save(path)
        doc.close()

        source = self.service.import_file(path, self.project["id"])
        self.service.parse_source(source["id"])
        annotations = self.service.list_annotations(source["id"])

        self.assertEqual(len(annotations), 1)
        item = annotations[0]
        self.assertIn("selected sentence", item["quoted_text"].lower())
        self.assertIn("prior sentence", item["anchor_context"].lower())
        self.assertIn("following sentence", item["anchor_context"].lower())
        self.assertGreater(item["anchor_confidence"], 0.9)

    def test_scanned_pdf_without_text_is_marked_failed_not_successful(self):
        import fitz
        path = self.root / "scanned_only.pdf"
        doc = fitz.open()
        doc.new_page()
        doc.save(path)
        doc.close()
        source = self.service.import_file(path, self.project["id"])
        with self.assertRaisesRegex(ValueError, "扫描版"):
            self.service.parse_source(source["id"])
        stored = self.service.repository.get_source(source["id"])
        self.assertEqual(stored["status"], "PARSE_FAILED")
        self.assertEqual(self.service.repository.latest_parse_run(source["id"]), None)

    def test_docx_parser_extracts_paragraphs_tables_and_word_comments(self):
        from docx import Document
        docx_path = self.root / "reviewed.docx"
        document = Document()
        document.core_properties.title = "A DOCX Research Paper"
        document.core_properties.author = "Researcher"
        document.add_heading("Abstract", level=1)
        document.add_paragraph("This paper studies structured temporal learning.")
        document.add_heading("1 Introduction", level=1)
        document.add_paragraph("The main challenge is stable correspondence.")
        table = document.add_table(rows=1, cols=2)
        table.rows[0].cells[0].text = "Metric"
        table.rows[0].cells[1].text = "Value"
        document.save(docx_path)

        # Add a standard Word comments part and its anchor markers.
        with zipfile.ZipFile(docx_path, "r") as archive:
            entries = {name: archive.read(name) for name in archive.namelist()}
        ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
        ET.register_namespace("w", ns)
        root_xml = ET.fromstring(entries["word/document.xml"])
        paragraph_nodes = list(root_xml.iter(f"{{{ns}}}p"))
        target = next(
            p for p in paragraph_nodes
            if "The main challenge" in "".join(
                x.text or "" for x in p.iter(f"{{{ns}}}t")
            )
        )
        start = ET.Element(f"{{{ns}}}commentRangeStart", {f"{{{ns}}}id": "0"})
        end = ET.Element(f"{{{ns}}}commentRangeEnd", {f"{{{ns}}}id": "0"})
        target.insert(0, start)
        target.append(end)
        run = ET.SubElement(target, f"{{{ns}}}r")
        ET.SubElement(run, f"{{{ns}}}commentReference", {f"{{{ns}}}id": "0"})
        entries["word/document.xml"] = ET.tostring(
            root_xml, encoding="utf-8", xml_declaration=True
        )
        comments_root = ET.Element(f"{{{ns}}}comments")
        comment = ET.SubElement(
            comments_root, f"{{{ns}}}comment",
            {f"{{{ns}}}id": "0", f"{{{ns}}}author": "Supervisor",
            f"{{{ns}}}date": "2026-11-04T00:00:00Z"},
        )
        comment_p = ET.SubElement(comment, f"{{{ns}}}p")
        comment_r = ET.SubElement(comment_p, f"{{{ns}}}r")
        comment_t = ET.SubElement(comment_r, f"{{{ns}}}t")
        comment_t.text = "Clarify the research gap."
        entries["word/comments.xml"] = ET.tostring(
            comments_root, encoding="utf-8", xml_declaration=True
        )
        with zipfile.ZipFile(docx_path, "w", zipfile.ZIP_DEFLATED) as archive:
            for name, data in entries.items():
                archive.writestr(name, data)

        source = self.service.import_file(docx_path, self.project["id"])
        self.service.parse_source(source["id"])
        sections = self.service.list_sections(source["id"])
        annotations = self.service.list_annotations(source["id"])
        text = "\n".join(x["content"] for x in sections)

        self.assertIn("The main challenge", text)
        self.assertIn("Metric | Value", text)
        self.assertEqual(len(annotations), 1)
        self.assertEqual(annotations[0]["author"], "Supervisor")
        self.assertIn("The main challenge is stable correspondence", annotations[0]["anchor_context"])

    def test_latex_parser_extracts_title_author_abstract_sections_and_bibitem(self):
        tex = self.root / "paper.tex"
        tex.write_text(
            r"""
\title{A New Temporal Method}
\author{Alice Researcher \and Bob Scientist}
\begin{abstract}
We study temporal segmentation.
\end{abstract}
\section[Intro]{Introduction}
The challenge is correspondence under change.
\section{Method}
We propose a distribution-level method.
\section{References}
\bibitem{doe2024} Doe, A. 2024. A related paper. DOI: 10.1234/latex.2024
""",
            encoding="utf-8",
        )
        source = self.service.import_file(tex, self.project["id"])
        self.service.parse_source(source["id"])
        stored = self.service.repository.get_source(source["id"])
        sections = self.service.list_sections(source["id"])
        refs = self.service.repository.list_references(source["id"])

        self.assertEqual(stored["title"], "A New Temporal Method")
        self.assertEqual(stored["doi"], "10.1234/latex.2024")
        self.assertTrue(any(x["section_type"] == "ABSTRACT" for x in sections))
        self.assertTrue(any(x["section_type"] == "METHOD" for x in sections))
        self.assertEqual(refs[0]["doi"], "10.1234/latex.2024")

    def test_knowledge_candidates_require_verifiable_source_evidence(self):
        pdf = self.root / "paper.pdf"
        self.make_pdf(pdf)
        source = self.service.import_file(pdf, self.project["id"])
        self.service.parse_source(source["id"])
        candidates = self.service.extract_knowledge(
            source["id"], provider="fake", model="fake-model", client=FakeLLM()
        )
        self.assertEqual(len(candidates), 1)
        candidate = candidates[0]
        self.assertTrue(candidate["evidence_verified"])
        self.assertEqual(candidate["status"], "PENDING_REVIEW")
        approved = self.service.review_knowledge_candidate(
            candidate["id"], approved=True, note="原文证据已核对"
        )
        self.assertEqual(approved["status"], "APPROVED")

        # Rejection remains available even for an ungrounded candidate.
        run = self.service.repository.latest_parse_run(source["id"])
        sections = self.service.repository.list_sections(source["id"], run["id"])
        bad = self.service.repository.create_knowledge_candidates(
            project_id=self.project["id"], source_id=source["id"],
            parse_run_id=run["id"],
            candidates=[{
                "candidate_type": "CONTRIBUTION",
                "title": "Unsupported",
                "statement": "This is unsupported.",
                "evidence": [{
                    "section_index": sections[0]["section_index"],
                    "quote": "A sentence that does not exist in the source.",
                    "verified": False,
                }],
                "evidence_verified": False,
            }],
            provider="test", model="test", prompt_version="test",
        )[0]
        with self.assertRaises(ValueError):
            self.service.review_knowledge_candidate(bad["id"], approved=True)
        rejected = self.service.review_knowledge_candidate(bad["id"], approved=False)
        self.assertEqual(rejected["status"], "REJECTED")

    def test_crossref_doi_import_creates_project_scoped_metadata_source(self):
        from unittest.mock import patch

        class FakeResponse:
            def __enter__(self):
                return self
            def __exit__(self, exc_type, exc, tb):
                return False
            def read(self):
                return json.dumps({
                    "message": {
                        "title": ["Crossref Test Paper"],
                        "author": [
                            {"given": "Alice", "family": "Researcher"},
                            {"given": "Bob", "family": "Scientist"},
                        ],
                        "published-print": {"date-parts": [[2025, 6, 1]]},
                        "container-title": ["Journal of Tests"],
                        "publisher": "Example Publisher",
                        "URL": "https://doi.org/10.1234/crossref.test",
                        "type": "journal-article",
                        "abstract": "<jats:p>Test abstract.</jats:p>",
                    }
                }).encode("utf-8")

        with patch(
            "scholar_rsi.services.literature_service.request.urlopen",
            return_value=FakeResponse(),
        ):
            source = self.service.import_doi(
                "https://doi.org/10.1234/crossref.test", self.project["id"]
            )

        self.assertEqual(source["title"], "Crossref Test Paper")
        self.assertEqual(source["authors"], ["Alice Researcher", "Bob Scientist"])
        self.assertEqual(source["publication_year"], 2025)
        self.assertEqual(source["publication"], "Journal of Tests")
        self.assertEqual(source["doi"], "10.1234/crossref.test")
        self.assertEqual(source["source_kind"], "PAPER")

    def test_github_repository_metadata_readme_and_tree_are_registered(self):
        service = FakeGitHubService(self.runtime.database, self.root)
        result = service.sync_github_repository(
            "https://github.com/example/demo.git", self.project["id"]
        )
        repo = self.service.repository.get_code_repository(result["source_id"])
        source = self.service.repository.get_source(result["source_id"])
        sections = self.service.list_sections(result["source_id"])

        self.assertEqual(repo["full_name"], "example/demo")
        self.assertEqual(repo["stars"], 17)
        self.assertEqual(len(repo["tree"]), 3)
        self.assertIn("reproducible temporal model", repo["readme_text"])
        self.assertEqual(source["source_kind"], "CODE_REPOSITORY")
        self.assertGreaterEqual(len(sections), 2)

    def test_invalid_github_urls_are_rejected_without_network(self):
        with self.assertRaises(ValueError):
            self.service.sync_github_repository(
                "http://github.com/example/demo", self.project["id"]
            )
        with self.assertRaises(ValueError):
            self.service.sync_github_repository(
                "https://evil.example/example/demo", self.project["id"]
            )


if __name__ == "__main__":
    unittest.main(verbosity=2)
