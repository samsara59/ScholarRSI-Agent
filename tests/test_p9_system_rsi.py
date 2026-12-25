"""Confirmed lessons only apply to individually chosen manuscripts."""

import json

from test_p11_autonomous_scheduler import ReviewFixture


class FeedbackTests(ReviewFixture):
    def test_apply_feedback_and_revoke(self):
        lesson = self.pair()
        service = self.rt.system_rsi
        target = self.create("C")
        with self.assertRaises(ValueError):
            service.decide(lesson, "apply", targets=[target])
        service.decide(lesson, "approve", rule="核对第一个结论")
        self.assertEqual(service.rules_for(target), [])
        service.decide(lesson, "apply", targets=[target])
        payload = dict(paper=target, key="intro", skill="journal-paper", task="审查")
        before = self.w.prepare(payload)
        self.assertEqual(json.loads(before["prompt"])["materials"]["rules"][0]["rule"], "核对第一个结论")
        result = service.decide(lesson, "feedback", paper=target, verdict="命中")
        self.assertTrue(result["change"]["feedback"][0]["independent"])
        self.assertEqual(len(service.list_evaluations(lesson)), 1)
        service.decide(lesson, "revoke")
        self.assertFalse(service.rules_for(target))
        with self.assertRaises(ValueError):
            self.w.invoke({**payload, "digest": before["digest"]})
        self.client.complete.assert_not_called()

    def test_false_alarm_stops_application_and_source_is_not_independent(self):
        key = self.pair()
        mid = self.lessons()[0]["change"]["sources"][0]["paper"]
        decide = self.rt.system_rsi.decide
        decide(key, "approve")
        decide(key, "apply", targets=[mid])
        result = decide(key, "feedback", paper=mid, verdict="误报")
        self.assertFalse(result["change"]["targets"])
        self.assertFalse(result["change"]["feedback"][0]["independent"])

    def test_rejection_survives_another_scan(self):
        self.rt.system_rsi.decide(self.pair(), "reject")
        self.rt.orchestrator.autonomous_scheduler_tick(self.pid)
        self.assertEqual([l["status"] for l in self.lessons()], ["REJECTED"])
