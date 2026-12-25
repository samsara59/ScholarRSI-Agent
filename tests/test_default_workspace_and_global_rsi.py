import tempfile
import unittest
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from scholar_rsi.services.runtime import P2Runtime


class DefaultWorkspaceAndGlobalRSITests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.runtime = P2Runtime(self.root / "core" / "db.sqlite3", self.root / "backups")

    def tearDown(self):
        self.runtime.shutdown()
        self.temp.cleanup()

    def test_default_workspace_is_created_and_selected_on_fresh_database(self):
        workspace = self.runtime.projects.get(self.runtime.default_workspace_id)
        self.assertIsNotNone(workspace)
        self.assertEqual(workspace["name"], "默认导入区")
        self.assertEqual(self.runtime.active_project_id, workspace["id"])
        self.assertEqual(self.runtime.settings.get("default_workspace_project_id"), workspace["id"])

    def test_default_workspace_is_stable_across_runtime_restarts(self):
        workspace_id = self.runtime.default_workspace_id
        self.runtime.shutdown()
        second = P2Runtime(self.root / "core" / "db.sqlite3", self.root / "backups")
        try:
            self.assertEqual(second.default_workspace_id, workspace_id)
            with second.database.read() as conn:
                count = conn.execute(
                    "SELECT COUNT(*) FROM projects WHERE slug LIKE 'default-research-inbox-%'"
                ).fetchone()[0]
            self.assertEqual(count, 1)
        finally:
            second.shutdown()

    def test_legacy_saved_project_is_replaced_by_default_inbox_on_upgrade(self):
        legacy = self.runtime.create_project("P2_Global_Memory_Test")
        self.runtime.settings.set("active_project_explicit", False)
        self.runtime.shutdown()
        upgraded = P2Runtime(self.root / "core" / "db.sqlite3", self.root / "backups")
        try:
            self.assertNotEqual(upgraded.active_project_id, legacy["id"])
            self.assertEqual(upgraded.active_project_id, upgraded.default_workspace_id)
            self.assertIsNotNone(upgraded.projects.get(legacy["id"]))
        finally:
            upgraded.shutdown()

    def test_explicitly_selected_project_survives_restart(self):
        selected = self.runtime.create_project("My actual research project")
        self.runtime.shutdown()
        upgraded = P2Runtime(self.root / "core" / "db.sqlite3", self.root / "backups")
        try:
            self.assertEqual(upgraded.active_project_id, selected["id"])
        finally:
            upgraded.shutdown()

    def test_automatic_review_pool_respects_membership_and_confirmation(self):
        first = self.runtime.create_project("First paper")
        second = self.runtime.projects.create("Second paper")
        manuscripts = []
        for project in (first, second):
            manuscripts.append(self.runtime.manuscripts.create_manuscript(
                project_id=project["id"], title=f"Manuscript {project['name']}",
                document_type="JOURNAL_ARTICLE",
                sections=[{"key": "introduction", "title": "Introduction"}],
            ))
        self.runtime.critic.repository.add_annotation(
            project_id=first["id"], manuscript_id=manuscripts[0]["id"],
            category="证据不足", comment="Confirmed annotation A", quote="A grounded source quote", status="CONFIRMED"
        )
        self.runtime.critic.repository.add_annotation(
            project_id=second["id"], manuscript_id=manuscripts[1]["id"],
            category="证据不足", comment="Resolved annotation B", quote="Another grounded source quote", status="RESOLVED"
        )
        self.runtime.critic.repository.add_annotation(
            project_id=second["id"], manuscript_id=manuscripts[1]["id"],
            category="证据不足", comment="Pending annotation", quote="Pending quote", status="PENDING"
        )
        self.runtime.critic.repository.add_annotation(
            project_id=second["id"], manuscript_id=manuscripts[1]["id"],
            comment="Confirmed but no quote", quote="", status="CONFIRMED"
        )
        for project, expected in [(first, "Confirmed annotation A"), (second, "Resolved annotation B")]:
            rows = self.runtime.system_rsi.observe(project["id"])["证据不足"]
            self.assertEqual(len(rows), 1)
            self.assertIn(expected, next(iter(rows.values()))["text"])
        self.assertFalse(self.runtime.system_rsi.observe(self.runtime.default_workspace_id))
