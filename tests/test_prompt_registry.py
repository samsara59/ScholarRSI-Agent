import sqlite3
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path

from scholar_rsi.services.prompt_registry import PromptRegistry, DEFAULT_PROMPTS


class SQLiteTestDatabase:
    def __init__(self, path):
        self.path = path

    @contextmanager
    def read(self):
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
        finally:
            conn.close()

    @contextmanager
    def transaction(self):
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("BEGIN IMMEDIATE")
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()


class PromptRegistryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = SQLiteTestDatabase(str(Path(self.tmp.name) / "registry.sqlite"))
        self.registry = PromptRegistry(self.db)

    def tearDown(self):
        self.tmp.cleanup()

    def test_seeds_three_independent_prompt_roles(self):
        summary = self.registry.summary()
        self.assertEqual(set(summary), set(DEFAULT_PROMPTS))
        self.assertEqual(summary["pdf.rule_extraction"]["active_version"],
                         DEFAULT_PROMPTS["pdf.rule_extraction"]["version"])
        self.assertEqual(summary["critic.system_prompt"]["active_version"],
                         DEFAULT_PROMPTS["critic.system_prompt"]["version"])
        self.assertEqual(summary["writing.system_prompt"]["active_version"],
                         DEFAULT_PROMPTS["writing.system_prompt"]["version"])

    def test_default_seed_is_idempotent(self):
        self.registry.seed_defaults()
        self.registry.seed_defaults()
        self.assertEqual(
            len(self.registry.list_versions("writing.system_prompt")), 1
        )

    def test_candidate_is_append_only_and_evidence_linked(self):
        role = "writing.system_prompt"
        candidate = self.registry.register_candidate(
            role, "只允许使用有来源的实验结果。", version="writing-test-2",
            source="RSI_TEST", evidence_refs=["pdf:p12:q1"]
        )
        self.assertEqual(candidate["status"], "CANDIDATE")
        self.assertEqual(candidate["metadata"]["evidence_refs"], ["pdf:p12:q1"])
        self.assertEqual(
            self.registry.get_active(role)["version"],
            DEFAULT_PROMPTS[role]["version"]
        )
        self.assertEqual(len(self.registry.list_versions(role)), 2)

    def test_activate_and_rollback_restore_previous_version(self):
        role = "critic.system_prompt"
        original = self.registry.get_active(role)
        candidate = self.registry.register_candidate(
            role, original["content"] + "\n附加规则：批判必须引用原文。",
            version="critic-test-2", source="RSI_TEST",
            evidence_refs=["annotation:001"]
        )
        self.registry.activate(role, candidate["id"], reason="test quality gate PASS")
        self.assertEqual(self.registry.get_active(role)["id"], candidate["id"])
        restored = self.registry.rollback(role, reason="test rollback")
        self.assertEqual(restored["id"], original["id"])
        self.assertEqual(self.registry.get_active(role)["id"], original["id"])

    def test_rejects_unknown_role_and_empty_content(self):
        with self.assertRaises(ValueError):
            self.registry.get_active_prompt("unknown.role")
        with self.assertRaises(ValueError):
            self.registry.register_candidate(
                "writing.system_prompt", "", version="empty", source="test"
            )

    def test_duplicate_content_does_not_create_second_version(self):
        role = "pdf.rule_extraction"
        original = self.registry.get_active(role)
        same = self.registry.register_candidate(
            role, original["content"], version="pdf-duplicate",
            source="RSI_TEST"
        )
        self.assertEqual(same["id"], original["id"])
        self.assertEqual(len(self.registry.list_versions(role)), 1)


    def test_pdf_and_writing_services_resolve_registry_versions(self):
        from scholar_rsi.services.literature_service import LiteratureService
        from scholar_rsi.services.manuscript_service import ManuscriptService

        literature = object.__new__(LiteratureService)
        literature.prompt_registry = self.registry
        pdf_prompt = literature._active_knowledge_prompt()
        self.assertEqual(
            pdf_prompt["version"],
            DEFAULT_PROMPTS["pdf.rule_extraction"]["version"]
        )

        manuscript = object.__new__(ManuscriptService)
        manuscript.prompt_registry = self.registry
        writing_prompt = manuscript._active_writing_prompt()
        self.assertEqual(
            writing_prompt["version"],
            DEFAULT_PROMPTS["writing.system_prompt"]["version"]
        )

    def test_critic_service_uses_registry_when_no_p9_release_exists(self):
        from scholar_rsi.services.critic_service import CriticService

        critic = object.__new__(CriticService)
        critic.system_rsi = None
        critic.prompt_registry = self.registry
        self.assertEqual(
            critic._active_system_prompt(),
            DEFAULT_PROMPTS["critic.system_prompt"]["content"]
        )


if __name__ == "__main__":
    unittest.main()
