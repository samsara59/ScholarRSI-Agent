"""Codex proposal, source selection and version checks through the real application."""

from pathlib import Path
import tempfile
from scholar_rsi.adapters.codex import SkillLibrary
from test_p11_autonomous_scheduler import ReviewFixture


class AdapterTests(ReviewFixture):
    def test_manual_summary_records_sources_and_replays_same_run(self):
        sources = [dict(kind="revision", id=self.create(title), section="intro") for title in ("A", "B")]
        data = dict(skill="cross-paper-lessons", sources=sources, task="提炼自查项")
        req = self.w.prepare(data)
        self.client.complete.assert_not_called()
        self.client.complete.return_value = (
            '{"rule":"检查","scope":"范围","exception":"例外","test":"验证"}'
        )
        result = self.w.invoke(dict(**data, digest=req["digest"]))
        self.assertEqual(result["candidate"], self.lessons()[0]["id"])
        self.assertEqual(len(self.lessons()[0]["change"]["sources"]), 2)
        self.assertEqual(self.lessons()[0]["status"], "DRAFT")
        self.w.invoke(dict(**data, digest=req["digest"]))
        self.assertEqual(len(self.lessons()), 1)

    def test_identical_and_incomplete_sources_blocked(self):
        both = [
            dict(kind="revision", id=self.create(title, text="相同内容"), section="intro")
            for title in ("A", "B")
        ]
        for sources in (both, both[:1]):
            with self.assertRaises(ValueError):
                self.w.prepare(dict(skill="cross-paper-lessons", task="提炼", sources=sources))
        self.client.complete.assert_not_called()

    def test_old_preview_invalid_after_revision(self):
        mid = self.create("A")
        payload = dict(paper=mid, key="intro", skill="journal-paper", task="修改")
        req = self.w.prepare(payload)
        annotation = self.review(mid, "请补充证据")
        self.call("reply", dict(id=annotation["id"], text="核查", version=1, checked=True))
        self.call("save", dict(id=mid, key="intro", version=1, content="已修改"))
        self.assertTrue(self.w.overview()["reviews"][0]["stale"])
        with self.assertRaises(ValueError):
            self.w.invoke(dict(**payload, digest=req["digest"]))
        self.client.complete.assert_not_called()

    def test_rescan_and_disable_custom_skill(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.w.skills = SkillLibrary(tmp)
            f = Path(tmp) / "custom" / "SKILL.md"
            f.parent.mkdir()
            f.write_text("---\nname: demo\ndescription: Test\n---\nFirst", encoding="utf8")
            payload = dict(skill="demo", task="test")
            req = self.w.prepare(payload)
            f.write_text(f.read_text(encoding="utf8") + "!", encoding="utf8")
            with self.assertRaises(ValueError):
                self.w.invoke(dict(**payload, digest=req["digest"]))
            self.call("skill", dict(name="demo", enabled=False))
            with self.assertRaises(ValueError):
                self.w.prepare(payload)
            self.client.complete.assert_not_called()
