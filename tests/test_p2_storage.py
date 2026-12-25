"""P2 storage, memory, recovery and backup acceptance tests."""

import tempfile
import unittest
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from scholar_rsi.services.runtime import P2Runtime
from scholar_rsi.storage import Database


class P2StorageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.db_path = self.root / "core" / "scholar_rsi.sqlite3"
        self.backup_dir = self.root / "core" / "backups"
        self.runtime = P2Runtime(self.db_path, self.backup_dir)

    def tearDown(self):
        try:
            self.runtime.shutdown()
        finally:
            self.temp.cleanup()

    def test_schema_migration_is_idempotent_and_wal_enabled(self):
        Database(self.db_path)
        Database(self.db_path)
        with self.runtime.database.read() as conn:
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            journal = conn.execute("PRAGMA journal_mode").fetchone()[0]
        self.assertEqual(version, 12)
        self.assertEqual(journal.lower(), "wal")

    def test_project_creation_and_active_project_persist(self):
        project = self.runtime.create_project("Sample workspace", "test project")
        self.assertEqual(project["name"], "Sample workspace")
        self.assertEqual(self.runtime.active_project_id, project["id"])
        rt2 = P2Runtime(self.db_path, self.backup_dir)
        self.assertEqual(rt2.active_project_id, project["id"])
        rt2.shutdown()

    def test_session_project_and_global_memory_scopes(self):
        self.runtime.open_session()
        project = self.runtime.create_project("Memory scopes")
        session = self.runtime.add_memory(scope="SESSION", title="当前任务", content="继续完成P2")
        project_memory = self.runtime.add_memory(scope="PROJECT", title="项目约束", content="版本只追加")
        global_memory = self.runtime.add_memory(scope="GLOBAL", title="写作规则", content="引用编号不能充当主语")
        self.assertEqual(session["scope"], "SESSION")
        self.assertEqual(project_memory["project_id"], project["id"])
        self.assertIsNone(global_memory["project_id"])
        self.assertEqual(len(self.runtime.memories.list(scope="SESSION", session_id=self.runtime.session_id)), 1)
        self.assertEqual(len(self.runtime.memories.list(scope="PROJECT", project_id=project["id"])), 1)
        self.assertEqual(len(self.runtime.memories.list(scope="GLOBAL")), 1)

    def test_project_memory_requires_project_and_session_memory_requires_session(self):
        with self.assertRaises(ValueError):
            self.runtime.memories.create(scope="PROJECT", title="x", content="y")
        with self.assertRaises(ValueError):
            self.runtime.memories.create(scope="SESSION", title="x", content="y")

    def test_memory_update_archive_and_search(self):
        self.runtime.open_session()
        item = self.runtime.add_memory(scope="SESSION", title="引用规范", content="引用编号不能直接作主语", category="写作经验")
        hits = self.runtime.memories.search("引用编号")
        self.assertTrue(any(x["id"] == item["id"] for x in hits))
        updated = self.runtime.memories.update(
            item["id"], title="引用规范", content="引用编号不能直接作语法主语", category="写作经验"
        )
        self.assertIn("语法主语", updated["content"])
        self.runtime.memories.archive(item["id"])
        self.assertIsNotNone(self.runtime.memories.get(item["id"])["archived_at"])
        self.assertEqual(self.runtime.memories.list(scope="SESSION", session_id=self.runtime.session_id), [])

    def test_memory_search_respects_project_session_and_global_scope(self):
        self.runtime.open_session()
        project_a = self.runtime.create_project("Search A")
        session_a = self.runtime.session_id
        self.runtime.add_memory(scope="PROJECT", title="A private", content="project-a-token", category="NOTE")
        self.runtime.add_memory(scope="SESSION", title="A session", content="session-a-token", category="NOTE")
        self.runtime.add_memory(scope="GLOBAL", title="Shared", content="global-shared-token", category="NOTE")
        self.runtime.create_project("Search B")
        self.runtime.add_memory(scope="PROJECT", title="B private", content="project-b-token", category="NOTE")
        results = self.runtime.memories.search(
            "token", project_id=project_a["id"], session_id=session_a
        )
        contents = {item["content"] for item in results}
        self.assertIn("project-a-token", contents)
        self.assertIn("session-a-token", contents)
        self.assertIn("global-shared-token", contents)
        self.assertNotIn("project-b-token", contents)

    def test_artifact_versions_are_append_only(self):
        self.runtime.create_project("Manuscript")
        first = self.runtime.store_artifact(
            "manuscript_version", "Introduction", {"content": "V1"}, append_version=True
        )
        second = self.runtime.store_artifact(
            "manuscript_version", "Introduction", {"content": "V2"}, append_version=True
        )
        self.assertEqual((first["version_no"], second["version_no"]), (1, 2))
        self.assertEqual(second["supersedes_id"], first["id"])
        self.assertEqual(self.runtime.artifacts.get(first["id"])["payload"]["content"], "V1")

    def test_snapshot_checksum_and_context_recovery(self):
        project = self.runtime.create_project("Recovery")
        self.runtime.add_memory(scope="PROJECT", title="关键决策", content="先保存快照")
        snapshot = self.runtime.create_snapshot("TEST_RECOVERY")
        recovered = self.runtime.context.recover_latest(project_id=project["id"], session_id=self.runtime.session_id)
        self.assertEqual(recovered["id"], snapshot["id"])
        self.assertEqual(recovered["content"]["project"]["id"], project["id"])

    def test_crash_recovery_reuses_active_session(self):
        self.runtime.create_project("Crash recovery")
        self.runtime.add_memory(scope="PROJECT", title="resume", content="keep context")
        old_session = self.runtime.session_id
        self.runtime.create_snapshot("CRASH_TEST")
        # Do not call shutdown: emulate a process interruption.
        second = P2Runtime(self.db_path, self.backup_dir)
        resumed = second.open_session()
        self.assertEqual(resumed, old_session)
        self.assertIsNotNone(second.recovery_context)
        second.shutdown()

    def test_task_run_state_and_audit_event(self):
        self.runtime.create_project("Tasks")
        task = self.runtime.create_task_run("indexing", "Index paper", {"source": "a.pdf"})
        updated = self.runtime.update_task_run(task["id"], status="FAILED", error_text="test failure", finished=True)
        self.assertEqual(updated["status"], "FAILED")
        self.assertEqual(updated["error_text"], "test failure")
        events = self.runtime.events.list(project_id=self.runtime.active_project_id)
        self.assertTrue(any(x["event_type"] == "TASK_STATUS_CHANGED" for x in events))

    def test_potential_conflicts_are_candidates_not_auto_resolved(self):
        self.runtime.create_project("Conflicts")
        self.runtime.add_memory(scope="PROJECT", title="训练策略", content="使用固定学习率", category="方法经验")
        self.runtime.add_memory(scope="PROJECT", title="训练策略", content="使用余弦退火学习率", category="方法经验")
        candidates = self.runtime.detect_potential_memory_conflicts()
        self.assertEqual(len(candidates), 1)
        self.assertEqual(candidates[0]["status"], "PENDING_REVIEW")
        reviewed = self.runtime.memory_conflicts.review(candidates[0]["id"], "REJECTED", "上下文不同，不构成冲突")
        self.assertEqual(reviewed["status"], "REJECTED")

    def test_backup_integrity_hash_and_restore(self):
        self.runtime.create_project("Backup")
        self.runtime.add_memory(scope="PROJECT", title="备份前", content="保留这条记录")
        backup = self.runtime.create_backup("test")
        self.runtime.add_memory(scope="PROJECT", title="备份后", content="恢复后不应存在")
        restored = self.runtime.backups.restore_backup(backup["path"], confirm=True)
        self.assertEqual(restored["integrity_check"], "ok")
        titles = {x["title"] for x in self.runtime.memories.list(scope="PROJECT", project_id=self.runtime.active_project_id)}
        self.assertIn("备份前", titles)
        self.assertNotIn("备份后", titles)
        self.assertTrue(Path(restored["pre_restore_safety_backup"]).is_file())

    def test_backup_hash_tampering_is_rejected(self):
        backup = self.runtime.create_backup("tamper-test")
        with Path(backup["path"]).open("ab") as stream:
            stream.write(b"tampered")
        with self.assertRaises(ValueError):
            self.runtime.backups.restore_backup(backup["path"], confirm=True)

    def test_backup_restore_requires_explicit_confirmation_and_managed_path(self):
        backup = self.runtime.create_backup("guard")
        with self.assertRaises(PermissionError):
            self.runtime.backups.restore_backup(backup["path"])
        with self.assertRaises(ValueError):
            self.runtime.backups.restore_backup(self.db_path, confirm=True)

    def test_project_rename_and_archive_preserve_historical_records(self):
        project = self.runtime.create_project("Before rename")
        self.runtime.add_memory(scope="PROJECT", title="Keep", content="Do not delete")
        renamed = self.runtime.rename_project(project["id"], "After rename")
        self.assertEqual(renamed["name"], "After rename")
        self.runtime.archive_project(project["id"])
        self.assertIsNone(self.runtime.active_project_id)
        self.assertNotIn(project["id"], {x["id"] for x in self.runtime.projects.list()})
        archived = self.runtime.projects.get(project["id"])
        self.assertEqual(archived["status"], "ARCHIVED")
        self.assertEqual(len(self.runtime.memories.list(scope="PROJECT", project_id=project["id"])), 1)

    def test_database_integrity_and_foreign_keys(self):
        self.runtime.create_project("Integrity")
        self.assertTrue(self.runtime.database.integrity_check()["ok"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
