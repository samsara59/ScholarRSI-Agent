"""P5 service acceptance tests with real SQLite/P4 retrieval and deterministic chat fakes."""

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
from scholar_rsi.storage.database import Database
from scholar_rsi.storage.idea_repository import ConcurrentIdeaUpdateError


class FakeIdeaChatClient:
    def __init__(self, *, invalid_citations=False, fail_task=None):
        self.calls = []
        self.invalid_citations = invalid_citations
        self.fail_task = fail_task

    def complete(self, *, system, prompt, model):
        payload = json.loads(prompt)
        task = payload["task"]
        self.calls.append({"task": task, "model": model, "system": system})
        if task == self.fail_task:
            raise RuntimeError(f"simulated {task} failure")
        evidence = payload.get("evidence", [])
        ids = [x["evidence_id"] for x in evidence]
        first = ids[0] if ids else "S1"
        second = ids[1] if len(ids) > 1 else first
        if self.invalid_citations:
            bad = "S999"
        else:
            bad = second

        if task == "identify_research_gaps":
            return json.dumps({
                "summary": "当前证据提示不同方法在长序列建模上存在评估边界。",
                "gaps": [{
                    "title": "长序列场景下的机制性评估缺口",
                    "gap_type": "EVALUATION_GAP",
                    "description": "已有方法对长序列中的误差累积机制缺少统一验证。",
                    "supporting_evidence_ids": [first],
                    "counter_evidence_ids": [second],
                    "why_it_matters": "可能影响方法的可迁移性判断。",
                    "falsifiable_question": "控制数据与计算预算后，误差是否随序列长度系统增长？",
                    "confidence": 0.72,
                    "limitations": ["当前仅检索到项目内论文片段。"],
                }],
                "coverage_limitations": ["不是穷尽性系统综述。"],
                "unresolved_questions": ["需要更多领域论文验证。"],
            }, ensure_ascii=False)
        if task == "generate_research_ideas":
            return json.dumps({
                "ideas": [{
                    "title": "基于结构化记忆的长序列误差诊断",
                    "problem": "长序列模型可能存在误差累积。",
                    "research_question": "结构化记忆能否降低长序列误差累积？",
                    "hypothesis": "在相同计算预算下，结构化记忆将降低长序列预测误差。",
                    "novelty_claim": "重点在于误差状态的结构化更新机制，而非增加记忆模块。",
                    "closest_prior_work": [{"work": "已有长序列建模研究", "evidence_ids": [first], "similarity": "都使用历史上下文", "difference": "本 Idea 显式建模误差状态"}],
                    "minimal_methodological_delta": "将误差状态作为可更新的结构化记忆变量。",
                    "mechanism": "按可检验的状态转移规则更新记忆。",
                    "expected_contribution": "形成可验证的长序列误差诊断机制。",
                    "falsifiable_predictions": ["误差随序列长度增长的斜率降低。"],
                    "experimental_requirements": ["长序列数据", "固定计算预算", "误差增长曲线"],
                    "feasibility": "需要构造可控长度的序列实验。",
                    "risks": ["结构化记忆可能引入额外计算成本。"],
                    "open_questions": ["记忆更新频率如何设定？"],
                    "evidence_ids": [first, second],
                }]
            }, ensure_ascii=False)
        if task == "battle_support":
            return json.dumps({
                "position": "有条件支持",
                "arguments": [{"claim": "已有研究显示长序列误差值得分析。", "evidence_ids": [first], "reasoning": "原文讨论了序列建模局限。"}],
                "strengths": ["研究问题可测量。"],
                "limitations": ["仍需控制数据偏差。"],
                "overall_confidence": 0.7,
            }, ensure_ascii=False)
        if task == "battle_opposition":
            return json.dumps({
                "position": "有条件反对",
                "counterarguments": [{"claim": "已有方法可能已覆盖部分记忆机制。", "evidence_ids": [bad], "reasoning": "需要进一步核对最近邻工作。", "severity": "HIGH"}],
                "closest_prior_work": [{"work": "相近长序列模型", "evidence_ids": [second], "similarity": "使用历史上下文", "difference": "具体机制需要核查"}],
                "alternative_explanations": ["数据规模可能解释性能变化。"],
                "failure_conditions": ["控制预算后收益消失。"],
                "unresolved_questions": ["是否已有等价机制？"],
                "overall_confidence": 0.65,
            }, ensure_ascii=False)
        if task == "battle_independent_judgment":
            return json.dumps({
                "verdict": "PROMISING",
                "scores": {
                    "novelty": 3.5, "evidence_strength": 4,
                    "falsifiability": 4.5, "methodological_delta": 3.5,
                    "feasibility": 4, "significance": 3.5,
                },
                "summary": "Idea 有可检验方向，但必须完成最近邻方法排查。",
                "critical_issues": ["最小方法学增量需要更严格对比。"],
                "revision_requirements": ["补充最近邻方法的机制差异表。"],
                "decision_basis": [{"claim": "现有证据支持该方向值得进一步实验验证。", "evidence_ids": [first, second]}],
                "unresolved_questions": ["是否存在未检索到的等价方法？"],
            }, ensure_ascii=False)
        raise AssertionError(f"Unexpected task: {task}")


class P5IdeaServiceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.runtime = P2Runtime(
            self.root / "data" / "core" / "scholar_rsi.sqlite3",
            self.root / "data" / "core" / "backups",
        )
        self.project = self.runtime.create_project("P5 Idea Test")
        self.sources = [
            self._add_and_index("long_sequence_a.md", "Long Sequence Study A",
                "This paper studies temporal modeling and long sequence prediction. "
                "The method evaluates memory usage, sequence length and prediction errors. "
                "A limitation is that error accumulation is not systematically evaluated."),
            self._add_and_index("long_sequence_b.md", "Long Sequence Study B",
                "This paper studies temporal modeling and long sequence prediction. "
                "The method compares recurrent context and attention mechanisms. "
                "A limitation is that evaluation under fixed compute budgets remains unclear."),
        ]

    def tearDown(self):
        try:
            self.runtime.shutdown(backup=False)
        finally:
            self.temp.cleanup()

    def _add_and_index(self, filename, title, body):
        path = self.root / filename
        path.write_text(f"# Abstract\n\n{body}\n\n# Method\n\n{body}\n", encoding="utf-8")
        source = self.runtime.literature.import_file(path, self.project["id"], title=title)
        parsed = self.runtime.literature.parse_source(source["id"])
        self.assertEqual(parsed["status"], "PARSED")
        indexed = self.runtime.rag.index_source(source["id"], chunk_size=300, overlap=40)
        self.assertEqual(indexed["status"], "COMPLETED")
        return source

    def test_schema_v4_migration_is_additive_and_idempotent(self):
        self.runtime.add_memory(scope="PROJECT", title="keep", content="P2 survives P5")
        Database(self.runtime.database.path)
        with self.runtime.database.read() as conn:
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            memory = conn.execute("SELECT content FROM memory_items WHERE title='keep'").fetchone()
            tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        self.assertEqual(version, 12)
        self.assertEqual(memory["content"], "P2 survives P5")
        self.assertTrue({"research_gaps", "research_ideas", "idea_versions", "idea_battle_runs", "idea_human_decisions"}.issubset(tables))

    def test_schema_v3_to_v4_migration_preserves_p2_p3_p4_records(self):
        self.runtime.add_memory(scope="PROJECT", title="pre P5 memory", content="preserve")
        with self.runtime.database.read() as conn:
            chunk_count_before = conn.execute("SELECT COUNT(*) FROM literature_chunks").fetchone()[0]
        with self.runtime.database.transaction() as conn:
            conn.execute("PRAGMA user_version=3")
            for table in (
                "idea_human_decisions", "idea_battle_runs", "idea_evidence_links",
                "idea_versions", "research_ideas", "research_gap_decisions",
                "research_gap_evidence_links", "research_gaps",
            ):
                conn.execute(f"DROP TABLE IF EXISTS {table}")
        Database(self.runtime.database.path)
        with self.runtime.database.read() as conn:
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            memory = conn.execute("SELECT content FROM memory_items WHERE title='pre P5 memory'").fetchone()
            chunk_count_after = conn.execute("SELECT COUNT(*) FROM literature_chunks").fetchone()[0]
            p5_tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        self.assertEqual(version, 12)
        self.assertEqual(memory["content"], "preserve")
        self.assertEqual(chunk_count_after, chunk_count_before)
        self.assertTrue({"research_gaps", "research_ideas", "idea_versions", "idea_battle_runs"}.issubset(p5_tables))

    def test_manual_draft_and_append_only_versions(self):
        idea = self.runtime.ideas.create_draft(
            project_id=self.project["id"], title="Manual idea",
            problem="A testable research problem.", hypothesis="H1 can be falsified.",
        )
        self.assertEqual(idea["status"], "DRAFT")
        v2 = self.runtime.ideas.update_version(
            idea["id"], title="Manual idea revised",
            content={"problem": "Revised problem", "hypothesis": "H2"},
            expected_version=1, change_reason="Clarify the hypothesis",
        )
        self.assertEqual(v2["version_no"], 2)
        self.assertEqual(len(self.runtime.ideas.list_versions(idea["id"])), 2)
        self.assertEqual(self.runtime.ideas.list_versions(idea["id"])[-1]["content"]["problem"], "A testable research problem.")

    def test_stale_idea_version_is_rejected(self):
        idea = self.runtime.ideas.create_draft(project_id=self.project["id"], title="Concurrency", problem="P")
        self.runtime.ideas.update_version(
            idea["id"], title="Concurrency", content={"problem": "V2"},
            expected_version=1, change_reason="V2",
        )
        with self.assertRaises(ConcurrentIdeaUpdateError):
            self.runtime.ideas.update_version(
                idea["id"], title="Concurrency", content={"problem": "Stale"},
                expected_version=1, change_reason="Stale edit",
            )

    def test_gap_discovery_is_evidence_grounded_and_pending_review(self):
        fake = FakeIdeaChatClient()
        gap = self.runtime.ideas.discover_gaps(
            project_id=self.project["id"], research_question="temporal modeling long sequence limitations",
            retrieval_mode="keyword", chat_client=fake, top_k=10,
        )
        self.assertEqual(gap["status"], "GAP_PENDING_HUMAN_REVIEW")
        self.assertGreaterEqual(len(gap["evidence_packet"]["evidence"]), 2)
        self.assertEqual(gap["result"]["gaps"][0]["evidence_status"], "CITATIONS_VALID")
        self.assertEqual(len(fake.calls), 1)

    def test_gap_requires_two_distinct_indexed_sources(self):
        other = self.runtime.create_project("No evidence project", activate=False)
        with self.assertRaisesRegex(ValueError, "至少需要当前项目"):
            self.runtime.ideas.discover_gaps(
                project_id=other["id"], research_question="temporal modeling",
                retrieval_mode="keyword", chat_client=FakeIdeaChatClient(),
            )

    def test_gap_decision_is_human_and_idea_generation_requires_acceptance(self):
        fake = FakeIdeaChatClient()
        gap = self.runtime.ideas.discover_gaps(
            project_id=self.project["id"], research_question="temporal modeling long sequence limitations",
            retrieval_mode="keyword", chat_client=fake,
        )
        with self.assertRaisesRegex(ValueError, "人工接受"):
            self.runtime.ideas.generate_ideas(
                project_id=self.project["id"], research_brief="long sequence modeling",
                gap_id=gap["id"], chat_client=fake, retrieval_mode="keyword",
            )
        accepted = self.runtime.ideas.decide_gap(gap["id"], decision="ACCEPT", reviewer="tester", reason="Evidence supports further investigation")
        self.assertEqual(accepted["status"], "ACCEPTED")
        ideas = self.runtime.ideas.generate_ideas(
            project_id=self.project["id"], research_brief="long sequence modeling",
            gap_id=gap["id"], chat_client=fake, retrieval_mode="keyword",
        )
        self.assertEqual(len(ideas), 1)
        self.assertEqual(ideas[0]["status"], "GENERATED_PENDING_HUMAN_REVIEW")
        self.assertEqual(ideas[0]["origin_gap_id"], gap["id"])
        self.assertGreater(len(ideas[0]["evidence_packet"]["evidence"]), 1)

    def test_generated_idea_evidence_links_are_persisted(self):
        ideas = self.runtime.ideas.generate_ideas(
            project_id=self.project["id"], research_brief="temporal modeling long sequence limitations",
            chat_client=FakeIdeaChatClient(), retrieval_mode="keyword",
        )
        idea = ideas[0]
        with self.runtime.database.read() as conn:
            count = conn.execute(
                "SELECT COUNT(*) FROM idea_evidence_links WHERE idea_version_id=?",
                (idea["version_id"],),
            ).fetchone()[0]
        self.assertGreaterEqual(count, 2)

    def test_battle_runs_three_separate_roles_and_waits_for_human_decision(self):
        idea = self.runtime.ideas.create_draft(
            project_id=self.project["id"], title="Long sequence idea",
            problem="temporal modeling long sequence error accumulation",
            hypothesis="A structured memory reduces error growth.",
            novelty_claim="Explicit error state update mechanism.",
            methodological_delta="Add an explicit state transition for error memory.",
        )
        fake = FakeIdeaChatClient()
        battle = self.runtime.ideas.run_battle(
            idea_id=idea["id"], project_id=self.project["id"],
            chat_client=fake, retrieval_mode="keyword", llm_model="fake-main",
            judge_model="fake-judge",
        )
        self.assertEqual(battle["status"], "COMPLETED")
        self.assertEqual([x["task"] for x in fake.calls], [
            "battle_support", "battle_opposition", "battle_independent_judgment"
        ])
        self.assertEqual(fake.calls[-1]["model"], "fake-judge")
        self.assertTrue(battle["judge"]["citation_integrity"]["valid"])
        self.assertEqual(battle["judge"]["status"], "MODEL_JUDGMENT_PENDING_HUMAN_REVIEW")
        self.assertEqual(self.runtime.ideas.get_idea(idea["id"])["status"], "BATTLE_COMPLETED_PENDING_HUMAN_REVIEW")

    def test_human_approval_requires_completed_battle(self):
        idea = self.runtime.ideas.create_draft(project_id=self.project["id"], title="No battle", problem="P")
        with self.assertRaisesRegex(ValueError, "必须完成当前版本的 BATTLE"):
            self.runtime.ideas.decide_idea(
                idea["id"], version_no=1, decision="APPROVE", reviewer="tester"
            )

    def test_invalid_model_citations_are_flagged_and_approval_override_requires_reason(self):
        idea = self.runtime.ideas.create_draft(
            project_id=self.project["id"], title="Citation test",
            problem="temporal modeling long sequence limitations",
        )
        battle = self.runtime.ideas.run_battle(
            idea_id=idea["id"], project_id=self.project["id"],
            chat_client=FakeIdeaChatClient(invalid_citations=True),
            retrieval_mode="keyword",
        )
        self.assertFalse(battle["judge"]["citation_integrity"]["valid"])
        with self.assertRaisesRegex(ValueError, "至少 10 个字符"):
            self.runtime.ideas.decide_idea(
                idea["id"], version_no=1, decision="APPROVE",
                reviewer="tester", reason="ok", battle_run_id=battle["id"],
            )
        decision = self.runtime.ideas.decide_idea(
            idea["id"], version_no=1, decision="APPROVE",
            reviewer="tester", reason="已逐条核对原文，确认模型引用错误不影响本次人工判断。",
            battle_run_id=battle["id"],
        )
        self.assertEqual(decision["decision"], "APPROVE")

    def test_human_decisions_are_append_only_and_change_idea_status(self):
        idea = self.runtime.ideas.create_draft(project_id=self.project["id"], title="Decision history", problem="P")
        first = self.runtime.ideas.decide_idea(
            idea["id"], version_no=1, decision="REVISE", reviewer="tester", reason="Need more precise hypothesis"
        )
        second = self.runtime.ideas.decide_idea(
            idea["id"], version_no=1, decision="REJECT", reviewer="tester", reason="Not a viable direction"
        )
        self.assertNotEqual(first["id"], second["id"])
        self.assertEqual(len(self.runtime.ideas.list_decisions(idea["id"])), 2)
        self.assertEqual(self.runtime.ideas.get_idea(idea["id"])["status"], "REJECTED")

    def test_failed_battle_is_recorded_not_discarded(self):
        idea = self.runtime.ideas.create_draft(
            project_id=self.project["id"], title="Failure record",
            problem="temporal modeling long sequence limitations",
        )
        fake = FakeIdeaChatClient(fail_task="battle_opposition")
        with self.assertRaisesRegex(RuntimeError, "simulated battle_opposition"):
            self.runtime.ideas.run_battle(
                idea_id=idea["id"], project_id=self.project["id"],
                chat_client=fake, retrieval_mode="keyword",
            )
        history = self.runtime.ideas.list_battles(idea["id"])
        self.assertEqual(len(history), 1)
        self.assertEqual(history[0]["status"], "FAILED")
        self.assertIn("simulated battle_opposition", history[0]["error_text"])

    def test_legacy_p1_p2_idea_artifact_is_migrated_once_and_preserved(self):
        artifact = self.runtime.store_artifact(
            "idea_candidate", "Legacy idea",
            {"title": "Legacy idea", "problem": "Old problem", "hypothesis": "Old H1"},
            project_id=self.project["id"], status="REGISTERED_NOT_REVIEWED",
        )
        migrated = self.runtime.ideas.migrate_legacy_artifacts()
        self.assertEqual(migrated, 1)
        self.assertEqual(self.runtime.ideas.migrate_legacy_artifacts(), 0)
        idea = self.runtime.ideas.get_idea(artifact["id"])
        self.assertEqual(idea["content"]["problem"], "Old problem")
        self.assertEqual(idea["content"]["evidence_status"], "LEGACY_RECORD_NOT_EVIDENCE_VERIFIED")
        self.assertIsNotNone(self.runtime.artifacts.get(artifact["id"]))

    def test_evidence_links_cannot_cross_project_boundaries(self):
        search = self.runtime.rag.search(
            "temporal modeling long sequence", project_id=self.project["id"],
            mode="keyword", top_k=8,
        )
        packet = self.runtime.rag.build_evidence_packet(search)
        other = self.runtime.create_project("P5 Evidence Isolation", activate=False)
        with self.assertRaisesRegex(ValueError, "chunk/source/project"):
            self.runtime.ideas.repository.create_idea(
                project_id=other["id"], title="Cross-project evidence", content={"problem": "P"},
                evidence_packet=packet, status="DRAFT",
            )

    def test_p5_compatibility_artifact_is_not_migrated_as_a_duplicate(self):
        idea = self.runtime.ideas.create_draft(
            project_id=self.project["id"], title="Canonical P5 Idea", problem="P"
        )
        self.runtime.store_artifact(
            "idea_candidate", "Canonical P5 Idea",
            {"p5_managed": True, "p5_idea_id": idea["id"], "problem": "P"},
            project_id=self.project["id"], status="REGISTERED_NOT_REVIEWED",
        )
        self.assertEqual(self.runtime.ideas.migrate_legacy_artifacts(), 0)
        self.assertEqual(len(self.runtime.ideas.list_ideas(self.project["id"])), 1)

    def test_idea_and_gap_records_are_project_scoped(self):
        idea = self.runtime.ideas.create_draft(project_id=self.project["id"], title="Project A idea", problem="P")
        other = self.runtime.create_project("P5 Project B", activate=False)
        self.assertEqual(self.runtime.ideas.list_ideas(other["id"]), [])
        with self.assertRaisesRegex(ValueError, "不属于当前项目"):
            self.runtime.ideas.run_battle(
                idea_id=idea["id"], project_id=other["id"],
                chat_client=FakeIdeaChatClient(), retrieval_mode="keyword",
            )

    def test_database_integrity_after_gap_idea_battle_and_decision(self):
        fake = FakeIdeaChatClient()
        gap = self.runtime.ideas.discover_gaps(
            project_id=self.project["id"], research_question="temporal modeling long sequence limitations",
            retrieval_mode="keyword", chat_client=fake,
        )
        self.runtime.ideas.decide_gap(gap["id"], decision="ACCEPT", reviewer="tester")
        idea = self.runtime.ideas.generate_ideas(
            project_id=self.project["id"], research_brief="long sequence temporal modeling",
            gap_id=gap["id"], chat_client=fake, retrieval_mode="keyword",
        )[0]
        battle = self.runtime.ideas.run_battle(
            idea_id=idea["id"], project_id=self.project["id"],
            chat_client=fake, retrieval_mode="keyword",
        )
        self.runtime.ideas.decide_idea(
            idea["id"], version_no=1, decision="APPROVE", reviewer="tester",
            battle_run_id=battle["id"],
        )
        self.assertTrue(self.runtime.database.integrity_check()["ok"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
