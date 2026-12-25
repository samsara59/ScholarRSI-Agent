"""P4 RAG acceptance tests using local SQLite and deterministic fake models."""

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
from scholar_rsi.services.rag_service import (
    _split_section, _search_tokens,
)
from scholar_rsi.storage.database import Database


class FakeEmbeddingClient:
    """Deterministic two-dimensional vectors; no network or model dependency."""

    def embed(self, texts, *, model):
        vectors = []
        for text in texts:
            value = text.casefold()
            if "coronary" in value or "冠脉" in value or "artery" in value:
                vectors.append([1.0, 0.0])
            elif "transformer" in value or "attention" in value or "注意力" in value:
                vectors.append([0.0, 1.0])
            else:
                vectors.append([0.7, 0.7])
        return vectors


class FakeSynthesisClient:
    def complete(self, *, system, prompt, model):
        payload = json.loads(prompt)
        evidence = payload["evidence"]
        selected = []
        seen_sources = set()
        for item in evidence:
            if item["source_id"] not in seen_sources:
                selected.append(item)
                seen_sources.add(item["source_id"])
            if len(selected) == 2:
                break
        ids = [item["evidence_id"] for item in selected]
        return json.dumps({
            "synthesis": "两篇论文分别从不同机制讨论时序表征。",
            "claims": [
                {
                    "claim": "两篇论文关注时序表征，但采用的机制不同。",
                    "relation": "QUALIFIES",
                    "evidence_ids": ids + ["S999"],
                    "reasoning": "该结论仅概括当前检索到的两段证据。",
                }
            ],
            "disagreements": [],
            "limitations": ["检索片段不等同于全文系统性综述。"],
        }, ensure_ascii=False)


class P4RAGTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.db_path = self.root / "data" / "core" / "scholar_rsi.sqlite3"
        self.runtime = P2Runtime(
            self.db_path, self.root / "data" / "core" / "backups"
        )
        self.project = self.runtime.create_project("P4 RAG Test")
        self.rag = self.runtime.rag
        self.embedder = FakeEmbeddingClient()

    def tearDown(self):
        try:
            self.runtime.shutdown()
        finally:
            self.temp.cleanup()

    def add_markdown_source(self, filename, title, body):
        path = self.root / filename
        path.write_text(
            f"# Abstract\n\n{body}\n\n# Method\n\n"
            f"{body} The method is evaluated under controlled conditions.\n",
            encoding="utf-8",
        )
        source = self.runtime.literature.import_file(
            path, self.project["id"], title=title
        )
        parsed = self.runtime.literature.parse_source(source["id"])
        self.assertEqual(parsed["status"], "PARSED")
        return source

    def test_p4_p5_schema_migration_is_additive_and_preserves_p3_records(self):
        self.runtime.add_memory(
            scope="PROJECT", title="P2 memory", content="must survive P4"
        )
        source = self.add_markdown_source(
            "migration.md", "Migration Paper",
            "A study of coronary artery temporal segmentation."
        )
        with self.runtime.database.transaction() as conn:
            conn.execute("PRAGMA user_version=2")
            conn.execute("DROP TABLE IF EXISTS idea_human_decisions")
            conn.execute("DROP TABLE IF EXISTS idea_battle_runs")
            conn.execute("DROP TABLE IF EXISTS idea_evidence_links")
            conn.execute("DROP TABLE IF EXISTS idea_versions")
            conn.execute("DROP TABLE IF EXISTS research_ideas")
            conn.execute("DROP TABLE IF EXISTS research_gap_decisions")
            conn.execute("DROP TABLE IF EXISTS research_gap_evidence_links")
            conn.execute("DROP TABLE IF EXISTS research_gaps")
            conn.execute("DROP TABLE IF EXISTS rag_synthesis_runs")
            conn.execute("DROP TABLE IF EXISTS retrieval_embeddings")
            conn.execute("DROP TABLE IF EXISTS literature_chunks")
            conn.execute("DROP TABLE IF EXISTS retrieval_index_runs")
            conn.execute("DROP TABLE IF EXISTS literature_chunks_fts")
        migrated = Database(self.db_path)
        with migrated.read() as conn:
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            memory = conn.execute(
                "SELECT content FROM memory_items WHERE title='P2 memory'"
            ).fetchone()
            source_row = conn.execute(
                "SELECT title FROM literature_sources WHERE id=?",
                (source["id"],),
            ).fetchone()
            tables = {
                row[0] for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )
            }
        self.assertEqual(version, 12)
        self.assertEqual(memory["content"], "must survive P4")
        self.assertEqual(source_row["title"], "Migration Paper")
        self.assertTrue({
            "retrieval_index_runs", "literature_chunks", "retrieval_embeddings",
            "rag_synthesis_runs", "research_gaps", "research_ideas",
            "idea_versions", "idea_battle_runs", "idea_human_decisions",
        }.issubset(tables))

    def test_chunker_preserves_offsets_and_overlap(self):
        text = ("第一段。 " + "A" * 130 + "\n\n" + "第二段。 " + "B" * 130)
        chunks = _split_section(text, chunk_size=120, overlap=20)
        self.assertGreaterEqual(len(chunks), 2)
        for item in chunks:
            self.assertEqual(
                item["content"],
                text[item["char_start"]:item["char_end"]],
            )
        self.assertLess(chunks[0]["char_end"], len(text))
        self.assertGreaterEqual(chunks[0]["char_end"], chunks[1]["char_start"])

    def test_chinese_and_english_query_tokenization(self):
        tokens = _search_tokens("冠脉分割 coronary artery")
        self.assertIn("冠脉", tokens)
        self.assertIn("脉分", tokens)
        self.assertIn("coronary", tokens)
        self.assertIn("artery", tokens)

    def test_keyword_index_and_evidence_provenance(self):
        source = self.add_markdown_source(
            "coronary.md", "Coronary Temporal Study",
            "Coronary artery segmentation requires temporal consistency."
        )
        result = self.rag.index_source(source["id"], chunk_size=160, overlap=20)
        self.assertEqual(result["status"], "COMPLETED")
        self.assertGreater(result["chunk_count"], 0)

        search = self.rag.search(
            "coronary artery", project_id=self.project["id"], mode="keyword"
        )
        self.assertGreater(search["result_count"], 0)
        hit = search["results"][0]
        self.assertEqual(hit["source_id"], source["id"])
        self.assertTrue(hit["section_id"])
        self.assertTrue(hit["parse_run_id"])
        self.assertTrue(hit["content"])
        self.assertEqual(hit["citation_id"], "S1")
        packet = self.rag.build_evidence_packet(search)
        self.assertEqual(packet["evidence"][0]["source_id"], source["id"])
        self.assertEqual(packet["evidence"][0]["chunk_id"], hit["id"])

    def test_vector_retrieval_uses_configured_model(self):
        coronary = self.add_markdown_source(
            "coronary_vector.md", "Coronary Paper",
            "Coronary artery flow changes across temporal phases."
        )
        transformer = self.add_markdown_source(
            "transformer_vector.md", "Transformer Paper",
            "Transformer attention models long-range temporal dependencies."
        )
        for source in (coronary, transformer):
            self.rag.index_source(
                source["id"],
                embedding_provider="fake",
                embedding_model="test-embedding",
                embedding_client=self.embedder,
                chunk_size=180,
                overlap=20,
            )
        search = self.rag.search(
            "冠脉 artery", project_id=self.project["id"], mode="vector",
            embedding_provider="fake", embedding_model="test-embedding",
            embedding_client=self.embedder, top_k=5,
        )
        self.assertEqual(search["actual_mode"], "vector")
        self.assertGreater(search["result_count"], 0)
        self.assertEqual(search["results"][0]["source_id"], coronary["id"])
        self.assertGreaterEqual(search["results"][0]["vector_score"], 0.99)

    def test_hybrid_retrieval_fuses_keyword_and_vector_ranks(self):
        coronary = self.add_markdown_source(
            "hybrid_a.md", "Coronary Study",
            "Coronary artery flow is measured over time."
        )
        transformer = self.add_markdown_source(
            "hybrid_b.md", "Attention Study",
            "Transformer attention is used to model temporal context."
        )
        for source in (coronary, transformer):
            self.rag.index_source(
                source["id"],
                embedding_provider="fake",
                embedding_model="test-embedding",
                embedding_client=self.embedder,
                chunk_size=180,
                overlap=20,
            )
        search = self.rag.search(
            "coronary temporal", project_id=self.project["id"], mode="hybrid",
            embedding_provider="fake", embedding_model="test-embedding",
            embedding_client=self.embedder, top_k=5,
        )
        self.assertEqual(search["actual_mode"], "hybrid")
        self.assertGreater(search["result_count"], 0)
        self.assertTrue(any(x.get("lexical_rank") for x in search["results"]))
        self.assertTrue(any(x.get("vector_rank") for x in search["results"]))

    def test_reindex_is_idempotent_for_same_configuration(self):
        source = self.add_markdown_source(
            "idempotent.md", "Idempotent Study",
            "Coronary artery segmentation with temporal context."
        )
        first = self.rag.index_source(source["id"], chunk_size=180, overlap=20)
        second = self.rag.index_source(source["id"], chunk_size=180, overlap=20)
        self.assertEqual(first["index_run_id"], second["index_run_id"])
        self.assertEqual(second["status"], "REUSED")

    def test_project_isolation(self):
        source = self.add_markdown_source(
            "private.md", "Private Coronary Study",
            "Coronary artery segmentation."
        )
        self.rag.index_source(source["id"])
        other = self.runtime.create_project("Other project", activate=False)
        search = self.rag.search(
            "coronary", project_id=other["id"], mode="keyword"
        )
        self.assertEqual(search["result_count"], 0)

    def test_cross_paper_synthesis_flags_untrusted_citations(self):
        first = self.add_markdown_source(
            "synthesis_a.md", "Coronary Study",
            "Coronary flow changes across temporal phases."
        )
        second = self.add_markdown_source(
            "synthesis_b.md", "Attention Study",
            "Transformer attention models temporal dependencies."
        )
        for source in (first, second):
            self.rag.index_source(
                source["id"],
                embedding_provider="fake",
                embedding_model="test-embedding",
                embedding_client=self.embedder,
                chunk_size=180,
                overlap=20,
            )
        result = self.rag.synthesize(
            "compare temporal modeling approaches",
            project_id=self.project["id"],
            embedding_provider="fake",
            embedding_model="test-embedding",
            embedding_client=self.embedder,
            llm_client=FakeSynthesisClient(),
            require_cross_paper=True,
            top_k=10,
        )
        self.assertEqual(
            result["status"], "MODEL_SYNTHESIS_PENDING_HUMAN_REVIEW"
        )
        self.assertFalse(result["verified_fact"])
        self.assertTrue(result["claims"])
        claim = result["claims"][0]
        self.assertEqual(claim["evidence_status"], "UNSUPPORTED_OR_INVALID_CITATION")
        self.assertIn("S999", claim["invalid_evidence_ids"])
        self.assertEqual(len(claim["citations"]), 2)
        stored = self.rag.repository.get_synthesis(result["synthesis_id"])
        self.assertIsNotNone(stored)
        self.assertEqual(stored["status"], "MODEL_SYNTHESIS_PENDING_HUMAN_REVIEW")
        self.assertGreaterEqual(len(stored["evidence_packet"]["evidence"]), 2)
        self.assertEqual(
            len({item["source_id"] for item in stored["evidence_packet"]["evidence"]}), 2
        )
        history = self.rag.repository.list_syntheses(self.project["id"])
        self.assertEqual(len(history), 1)
        self.assertEqual(history[0]["id"], result["synthesis_id"])

    def test_keyword_fallback_works_without_fts5(self):
        source = self.add_markdown_source(
            "fallback.md", "Fallback Study",
            "Coronary artery segmentation requires stable temporal features."
        )
        self.rag.index_source(source["id"], chunk_size=180, overlap=20)
        self.rag.repository._fts_available = False
        search = self.rag.search(
            "coronary artery", project_id=self.project["id"], mode="keyword"
        )
        self.assertGreater(search["result_count"], 0)
        self.assertEqual(search["actual_mode"], "keyword")

    def test_hybrid_falls_back_to_keyword_without_vector_index(self):
        source = self.add_markdown_source(
            "hybrid_fallback.md", "Hybrid Fallback Study",
            "Coronary artery segmentation requires temporal consistency."
        )
        self.rag.index_source(source["id"], chunk_size=180, overlap=20)
        search = self.rag.search(
            "coronary artery", project_id=self.project["id"], mode="hybrid",
            embedding_provider="fake", embedding_model="missing-model",
            embedding_client=self.embedder,
        )
        self.assertEqual(search["actual_mode"], "keyword")
        self.assertTrue(search["warnings"])
        self.assertGreater(search["result_count"], 0)

    def test_vector_dimension_mismatch_is_rejected(self):
        source = self.add_markdown_source(
            "dimension.md", "Dimension Study",
            "Coronary artery temporal segmentation."
        )
        self.rag.index_source(
            source["id"],
            embedding_provider="fake",
            embedding_model="two-dim",
            embedding_client=self.embedder,
            chunk_size=180,
            overlap=20,
        )

        class WrongDimension:
            def embed(self, texts, *, model):
                return [[1.0, 0.0, 0.0] for _ in texts]

        with self.assertRaisesRegex(ValueError, "维度"):
            self.rag.search(
                "coronary", project_id=self.project["id"], mode="vector",
                embedding_provider="fake", embedding_model="two-dim",
                embedding_client=WrongDimension(),
            )

    def test_index_status_reports_text_and_vector_counts(self):
        source = self.add_markdown_source(
            "status.md", "Status Study",
            "Coronary artery temporal segmentation."
        )
        self.rag.index_source(
            source["id"],
            embedding_provider="fake",
            embedding_model="test-embedding",
            embedding_client=self.embedder,
            chunk_size=180,
            overlap=20,
        )
        status = self.rag.index_status(self.project["id"])
        self.assertEqual(status["indexed_sources"], 1)
        self.assertGreater(status["chunks"], 0)
        self.assertGreater(status["vector_chunks"], 0)


if __name__ == "__main__":
    unittest.main()
