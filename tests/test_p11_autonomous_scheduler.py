"""The scheduler observes human reviews without sending documents to a model."""

from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock

from scholar_rsi.application.workbench import Workbench
from scholar_rsi.services.runtime import P2Runtime

ROOT = Path(__file__).resolve().parents[1]


class ReviewFixture(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.rt = P2Runtime.from_project_root(Path(tmp.name))
        self.addCleanup(self.rt.shutdown)
        self.client = Mock()
        self.w = Workbench(self.rt, ROOT, self.client)
        self.call = self.w.dispatch
        self.pid = self.call("project", dict(title="校验"))["id"]

    def create(self, title, **kw):
        data = dict(title=title, type="JOURNAL_ARTICLE", text="正文 " + title, groups=[self.pid])
        return self.call("new", {**data, **kw})["id"]

    def review(self, mid, comment):
        return self.call(
            "review", dict(id=mid, key="intro", version=1, category="证据不足", comment=comment)
        )

    def lessons(self):
        return self.rt.system_rsi.list_candidates()

    def pair(self):
        self.review(self.create("A"), "缺少实验出处")
        self.review(self.create("B"), "主要主张缺少支持")
        return self.lessons()[0]["id"]


class SchedulerTests(ReviewFixture):
    def test_idempotent_offline(self):
        key = self.pair()
        self.rt.orchestrator.autonomous_scheduler_tick(self.pid)
        self.assertEqual([row["id"] for row in self.lessons()], [key])
        self.assertEqual(self.lessons()[0]["status"], "DRAFT")
        self.client.complete.assert_not_called()

    def test_paused_then_catch_up(self):
        self.call("auto", {"enabled": False})
        self.review(self.create("A"), "问题一")
        self.review(self.create("B"), "问题二")
        self.assertFalse(self.lessons())
        self.call("auto", {"enabled": True})
        self.assertEqual(len(self.lessons()), 1)

    def test_related_versions_do_not_count_twice(self):
        self.review(self.create("论文 v1"), "缺图")
        self.review(self.create("论文 v2"), "缺表")
        self.review(self.create("另一标题", family="论文"), "缺出处")
        self.assertFalse(self.lessons())

    def test_current_associations_define_project_scope(self):
        other = self.call("project", dict(title="其他"))["id"]
        self.review(self.create("A"), "问题一")
        b = self.create("B", groups=[other])
        self.review(b, "问题二")
        self.assertFalse(self.lessons())
        self.call("profile", dict(id=b, groups=[self.pid, other]))
        self.assertEqual([row["project_id"] for row in self.lessons()], [self.pid])

    def test_disabled_skill_prevents_automatic_candidates(self):
        self.call("skill", dict(name="cross-paper-lessons", enabled=False))
        self.review(self.create("A"), "问题一")
        self.review(self.create("B"), "问题二")
        self.assertFalse(self.lessons())

        self.call("skill", dict(name="cross-paper-lessons", enabled=True))
        self.assertEqual(len(self.lessons()), 1)
