"""Product acceptance for review evidence, rule changes and independent validation."""

import base64
import io
import json
import zipfile

from test_p11_autonomous_scheduler import ReviewFixture


class LessonWorkflow(ReviewFixture):
    def annotation(self, mid, comment="图表标注", category="FIGURE", status="CONFIRMED"):
        return self.rt.critic.repository.add_annotation(
            project_id=self.pid,
            manuscript_id=mid,
            section_key="intro",
            manuscript_version_no=1,
            source_type="PDF",
            comment=comment,
            quote="原文",
            category=category,
            status=status,
            source_locator="Page 3",
            provenance={"page_number": 3},
        )

    def test_confirmed_pdf_observation_does_not_silently_generate_rules(self):
        a = self.create("A", text="原文")
        b = self.create("B", text="原文及其他材料")
        x = self.annotation(a)
        y = self.annotation(b, "请标出纵轴单位")
        pending = self.annotation(b, status="PENDING")
        self.assertEqual(self.call("scan", {}), {"added": 0})
        topic = self.w.overview()["observations"][0]
        self.assertEqual((topic["families"], topic["pending"], topic["accepted"]), (2, 2, 0))
        with self.assertRaises(ValueError):
            self.call("classify", dict(ids=[x["id"], pending["id"]], topic="图表说明"))
        self.assertEqual(self.w.overview()["observations"][0]["pending"], 2)
        self.call("classify", dict(ids=[x["id"], y["id"]], topic="图表说明"))
        self.assertEqual(len(self.lessons()), 1)
        self.assertEqual(self.lessons()[0]["change"]["topic"], "图表说明")
        self.assertEqual(self.call("scan", {})["added"], 0)
        self.client.complete.assert_not_called()

    def test_one_paper_recap_separate_from_cross_paper_candidate(self):
        a = self.create("A", text="原文")
        keys = [self.annotation(a, c)["id"] for c in ["图例错位", "图例用词有误"]]
        self.call("classify", dict(ids=keys, topic="排版"))
        self.call("save", dict(id=a, key="intro", version=1, content="新原文"))
        payload = dict(mode="recap", review_ids=keys, skill="cross-paper-lessons", task="复盘")
        req = self.w.prepare(payload)
        self.client.complete.return_value = "有待核实"
        self.assertEqual(self.w.invoke(dict(**payload, digest=req["digest"])), {"text": "有待核实"})
        self.assertFalse(self.lessons())
        row = self.call("trace", {"id": keys[0]})
        self.assertEqual(
            (row["before"], row["after"], row["next_version"], row["page"]), ("原文", "新原文", 2, 3)
        )
        with self.assertRaises(ValueError):
            self.w.prepare(dict(payload, review_ids=keys + [self.annotation(self.create("B"))["id"]]))

    def test_review_trace_uses_version_at_review_and_preserves_history(self):
        mid = self.create("A", text="原文的版本")
        r = self.annotation(mid)
        self.call(
            "reply",
            dict(id=r["id"], text="初次回应", decision="大修", round="一", version=1, checked=True),
        )
        sec = self.call("addSection", dict(id=mid, title="结果"))
        self.call("save", dict(id=mid, key=sec["section_key"], content="其他章节修改", version=0))
        self.call("save", dict(id=mid, key="intro", content="修改后", version=1))
        row = self.call("trace", dict(id=r["id"]))
        self.assertEqual(row["next_version"], 3)
        self.assertTrue(row["stale"])
        self.call("reply", dict(id=r["id"], text="第二轮", round="二", version=3, checked=True))
        row = self.call("trace", dict(id=r["id"]))
        self.assertFalse(row["stale"])
        self.assertEqual(row["reply"]["history"][0]["decision"], "大修")
        self.assertEqual(
            self.call("snapshot", dict(id=mid, key="intro", version=1))["content"], "原文的版本"
        )

    def test_duplicate_and_ambiguous_alignment_do_not_infer_resolution(self):
        a = self.create("A", text="原文有两次原文")
        r = self.annotation(a)
        row = self.call("trace", dict(id=r["id"]))
        self.assertFalse(row["before"])
        self.assertEqual(row["anchor"], "未能唯一定位原文")
        self.assertFalse(row["reply"])

    def test_unrelated_edits_do_not_respawn_rejected_topic(self):
        key = self.pair()
        self.rt.system_rsi.decide(key, "reject")
        self.review(self.create("C"), "核对表格出处")
        self.assertEqual([r["status"] for r in self.lessons()], ["REJECTED"])

    def test_merging_families_suspends_rules_and_invalidates_previews(self):
        key = self.pair()
        svc = self.rt.system_rsi
        target = self.create("C")
        svc.decide(key, "approve")
        svc.decide(key, "apply", targets=[target])
        self.assertTrue(svc.rules_for(target))
        for s in self.lessons()[0]["change"]["sources"]:
            self.call("profile", dict(id=s["paper"], family="同一课题"))
        self.assertEqual(svc.rules_for(target), [])
        self.assertTrue(svc.get(key)["invalid"])
        with self.assertRaises(ValueError):
            svc.decide(key, "apply", targets=[target])
        svc.decide(key, "revoke")

    def test_thesis_chapter_and_its_source_are_one_study(self):
        source = self.create("会议原文")
        thesis = self.create("学位论文", type="DISSERTATION")
        self.call("profile", dict(id=thesis, mapping={"intro": source}, research_question="总问题"))
        self.review(source, "说明来源")
        self.review(thesis, "对应实验呢")
        self.assertFalse(self.lessons())
        payload = dict(
            skill="cross-paper-lessons",
            task="归纳",
            sources=[dict(kind="revision", id=mid, section="intro") for mid in (source, thesis)],
        )
        with self.assertRaises(ValueError):
            self.w.prepare(payload)
        preview = self.w.prepare(
            dict(skill="dissertation-synthesis", task="检查", paper=thesis, key="intro", outline=True)
        )
        self.assertIn("总问题", preview["prompt"])

    def test_versioned_refinement_pauses_only_failed_target_and_rechecks_holdout(self):
        key = self.pair()
        svc = self.rt.system_rsi
        c = self.create("C")
        d = self.create("D")
        svc.decide(key, "approve")
        svc.decide(key, "apply", targets=[c, d])
        with self.assertRaises(ValueError):
            svc.decide(key, "feedback", paper=c, version=7, verdict="命中")
        svc.decide(
            key,
            "feedback",
            paper=c,
            version=1,
            verdict="误报",
            condition="仅陈述研究假设",
            note="内部材料",
        )
        self.assertFalse(svc.rules_for(c))
        self.assertEqual(svc.rules_for(d)[0]["edition"], 1)
        rule = svc.get(key)
        self.assertEqual(rule["validation"]["误报"], 1)
        p = rule["change"]["pending"]
        self.assertIn("仅陈述研究假设", p["fields"]["exception"])
        self.assertNotIn("内部材料", str(p["fields"]))
        with self.assertRaises(ValueError):
            svc.decide(key, "accept", proposal_id="过时")
        svc.decide(key, "accept", proposal_id=p["id"])
        self.assertFalse(svc.rules_for(d))
        svc.decide(key, "apply", targets=[c, d])
        self.assertEqual(svc.rules_for(c)[0]["edition"], 2)
        self.assertNotIn("内部材料", str(svc.rules_for(c)))
        svc.decide(key, "feedback", paper=c, verdict="命中")
        self.assertFalse(svc.get(key)["validation"]["命中"])
        svc.decide(key, "feedback", paper=d, verdict="命中")
        self.assertEqual(svc.get(key)["validation"]["命中"], 1)
        self.assertEqual(len(svc.list_evaluations(key)), 3)
        with self.assertRaises(ValueError):
            svc.decide(key, "feedback", paper=d, verdict="命中")
        with self.assertRaises(ValueError):
            svc.decide(key, "apply", targets=[c], edition=1)
        svc.decide(key, "restore", restore=1)
        p = svc.get(key)["change"]["pending"]
        self.assertEqual(svc.rules_for(d)[0]["edition"], 2)
        svc.decide(key, "accept", proposal_id=p["id"])
        latest = svc.get(key)["change"]
        self.assertEqual((latest["edition"], len(latest["history"])), (3, 2))
        self.assertEqual(latest["exception"], latest["history"][0]["exception"])

    def test_codex_refinement_preview_includes_feedback_only_on_request(self):
        key = self.pair()
        svc = self.rt.system_rsi
        target = self.create("C")
        svc.decide(key, "approve")
        svc.decide(key, "apply", targets=[target])
        svc.decide(key, "feedback", paper=target, verdict="遗漏", note="未检查附录")
        payload = dict(lesson=key, skill="cross-paper-lessons", task="改进")
        req = self.w.prepare(payload)
        self.assertIn("未检查附录", req["prompt"])
        self.client.complete.assert_not_called()
        self.client.complete.return_value = json.dumps(
            dict(rule="核对附录", scope="图表", exception="背景", test="未见稿")
        )
        result = self.w.invoke({**payload, "digest": req["digest"]})
        self.assertEqual(result["fields"]["rule"], "核对附录")
        self.assertEqual(svc.get(key)["change"]["edition"], 1)

    def test_selected_text_is_the_only_body_in_request(self):
        mid = self.create("选区", text="仅此段。不要发送这一段。")
        data = dict(paper=mid, key="intro", skill="journal-paper", task="评审", selection="仅此段。")
        self.assertNotIn("不要发送", self.w.prepare(data)["prompt"])
        with self.assertRaises(ValueError):
            self.w.prepare(dict(data, selection="并未选中"))

    def test_pausing_automation_prevents_revision_suggestion_but_keeps_feedback(self):
        key = self.pair()
        c = self.create("C")
        svc = self.rt.system_rsi
        svc.decide(key, "approve")
        svc.decide(key, "apply", targets=[c])
        self.call("auto", {"enabled": False})
        self.call("decision", dict(id=key, event="feedback", options=dict(paper=c, verdict="误报")))
        self.assertIsNone(svc.get(key)["change"]["pending"])
        self.assertFalse(svc.rules_for(c))

    def test_batch_topics_use_only_selected_comments_and_require_confirmation(self):
        mid = self.create("机密稿名", text="不得被发送的正文")
        r = self.annotation(mid, comment="自定义示例问题", category="OTHER")
        self.annotation(mid, comment="未选择的意见")
        q = dict(mode="topics", skill="cross-paper-lessons", review_ids=[r["id"]], task="归类")
        req = self.w.prepare(q)
        for secret in ("机密稿名", "不得被发送的正文", "未选择的意见"):
            self.assertNotIn(secret, req["prompt"])
        self.client.complete.return_value = json.dumps(dict(topics=["评估范围"]))
        preview = self.w.invoke({**q, "digest": req["digest"]})
        self.assertEqual(preview["topics"], ["评估范围"])
        self.assertEqual(self.w.overview()["observations"][0]["pending"], 1)
        self.call("classify", dict(topics={r["id"]: preview["topics"][0]}))
        with self.assertRaises(ValueError):
            self.w.prepare(q)
        self.assertEqual(self.rt.critic.repository.get_annotation(r["id"])["category"], "OTHER")

    def test_stale_or_unstructured_suggestion_does_not_change_data(self):
        mid = self.create("A")
        key = self.annotation(mid)["id"]
        q = dict(mode="topics", skill="cross-paper-lessons", review_ids=[key], task="归类")
        q["digest"] = self.w.prepare(q)["digest"]
        self.client.complete.return_value = json.dumps(dict(topics=["问题一", "问题二"]))
        with self.assertRaises(ValueError):
            self.w.invoke(q)
        self.assertEqual(self.w.overview()["observations"][0]["pending"], 1)

        def change_during_request(**kwargs):
            self.call("classify", dict(ids=[key], topic="图表说明"))
            return json.dumps(dict(topics=["评估范围"]))

        self.client.complete.side_effect = change_during_request
        with self.assertRaises(ValueError):
            self.w.invoke(q)
        self.assertEqual(self.w.overview()["observations"][0]["topic"], "图表说明")

    def test_trial_reuses_no_raw_evidence_and_never_votes_for_user(self):
        key = self.pair()
        target = self.create("C")
        svc = self.rt.system_rsi
        payload = dict(
            paper=target,
            trial=key,
            edition=1,
            version=1,
            skill="journal-paper",
            task="检查",
            key="intro",
        )
        svc.decide(key, "approve")
        with self.assertRaises(ValueError):
            self.w.prepare(payload)
        svc.decide(key, "apply", targets=[target])
        req = self.w.prepare(payload)
        self.assertNotIn("缺少实验出处", req["prompt"])
        self.client.complete.return_value = "人工核对"
        self.w.invoke({**payload, "digest": req["digest"]})
        self.assertFalse(svc.list_evaluations(key))
        svc.decide(key, "revoke")
        with self.assertRaises(ValueError):
            self.w.invoke({**payload, "digest": req["digest"]})

    def test_manual_alignment_preserves_imported_text_and_can_be_cleared(self):
        mid = self.create("A", text="原文有两次原文")
        key = self.annotation(mid)["id"]
        for bad in ("原文", "不存在"):
            with self.assertRaises(ValueError):
                self.call("align", dict(id=key, quote=bad))
        self.call("align", dict(id=key, quote="两次原文"))
        row = self.call("trace", dict(id=key))
        self.assertEqual(
            (row["anchor"], row["quote"], row["aligned_quote"]), ("手动定位", "原文", "两次原文")
        )
        self.call("align", dict(id=key, quote=""))
        self.assertFalse(self.call("trace", dict(id=key))["before"])

    def test_word_upload_is_pending_deduplicated_and_checked_against_the_reviewed_version(self):
        mid = self.create("A", text="The result")
        new = self.call("addSection", dict(id=mid, title="方法"))
        self.call("save", dict(id=mid, key=new["section_key"], version=0, content="Methods"))
        buf = io.BytesIO()
        ns = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
        with zipfile.ZipFile(buf, "w") as f:
            f.writestr(
                "word/comments.xml",
                f'<w:comments {ns}><w:comment w:id="1" w:author="Reviewer A"><w:p><w:r><w:t>图表缺少单位</w:t></w:r></w:p></w:comment></w:comments>',
            )
            f.writestr(
                "word/document.xml",
                f'<w:document {ns}><w:body><w:p><w:commentRangeStart w:id="1"/><w:r><w:t>The result</w:t></w:r><w:commentRangeEnd w:id="1"/></w:p></w:body></w:document>',
            )
        args = dict(
            id=mid,
            key=new["section_key"],
            version=2,
            name="review.docx",
            data=base64.b64encode(buf.getvalue()).decode(),
        )
        with self.assertRaises(ValueError):
            self.call("importReviews", dict(args, version=1))
        self.assertEqual(self.call("importReviews", args)["imported_count"], 1)
        self.assertEqual(self.call("importReviews", args)["duplicate_count"], 1)
        row = self.w.overview()["reviews"][0]
        self.assertEqual((row["status"], row["topic"], row["reviewer"]), ("PENDING", "", "Reviewer A"))
        verify = dict(id=row["id"], version=1, key="intro", status="CONFIRMED")
        with self.assertRaises(KeyError):
            self.call("verify", dict(verify, key=new["section_key"]))
        self.call("verify", verify)
        with self.assertRaises(ValueError):
            self.call("verify", verify)
        row = self.w.overview()["reviews"][0]
        self.assertEqual(
            (row["status"], row["manuscript_version_no"], row["accepted"]), ("CONFIRMED", 1, False)
        )
        self.assertEqual(self.call("trace", dict(id=row["id"]))["anchor"], "已定位")
        self.client.complete.assert_not_called()

    def test_reject_or_defer_document_tags(self):
        mid = self.create("A")
        key = self.annotation(mid, category="证据不足", status="PENDING")["id"]
        with self.assertRaises(ValueError):
            self.call("reply", dict(id=key, text="test", version=1))
        self.call("verify", dict(id=key, version=1, key="intro", status="REJECTED"))
        self.assertFalse(self.w.overview()["reviews"])
        self.annotation(mid, category="证据不足")
        self.assertFalse(self.w.overview()["reviews"][0]["accepted"])
        self.assertEqual(self.rt.critic.repository.get_annotation(key)["status"], "REJECTED")

    def test_saved_recap_is_local_linked_and_marks_changes(self):
        mid = self.create("A", text="原文")
        ids = [self.annotation(mid)["id"]]
        report = self.call("recap", dict(review_ids=ids))
        self.assertEqual(report["observations"][0]["anchor"], "已定位")
        payload = dict(review_ids=ids, digest=report["digest"], title="图表", text="下一稿标明单位")
        memo = self.call("saveRecap", payload)
        self.assertEqual(self.w.overview()["recaps"][0]["id"], memo["id"])
        self.assertFalse(self.call("openRecap", memo)["stale"])
        self.call("save", dict(id=mid, key="intro", version=1, content="新稿"))
        self.assertTrue(self.call("openRecap", memo)["stale"])
        with self.assertRaises(ValueError):
            self.call("saveRecap", payload)
        with self.assertRaises(ValueError):
            self.call("openRecap", {"id": "lessons.auto"})
        self.assertFalse(self.lessons())
        self.client.complete.assert_not_called()

    def test_feedback_on_multiple_papers_extends_a_pending_revision(self):
        key = self.pair()
        svc = self.rt.system_rsi
        c, d = self.create("C"), self.create("D")
        svc.decide(key, "approve")
        svc.decide(key, "apply", targets=[c, d])
        svc.decide(key, "feedback", paper=c, verdict="误报", condition="仅背景介绍", note="私密记录")
        prior = svc.get(key)["change"]["pending"]
        svc.decide(key, "feedback", paper=d, verdict="遗漏", condition="也检查补充材料")
        updated = svc.get(key)["change"]["pending"]
        self.assertIn("仅背景介绍", updated["fields"]["exception"])
        self.assertIn("也检查补充材料", updated["fields"]["scope"])
        self.assertNotIn("私密记录", str(updated))
        with self.assertRaises(ValueError):
            svc.decide(key, "accept", proposal_id=prior["id"])
        svc.decide(key, "accept", proposal_id=updated["id"])
        self.assertFalse(svc.get(key)["change"]["targets"])

    def test_idea_links_protocol_in_same_project_separately_from_results(self):
        self.call("idea", dict(project=self.pid, title="选择外部数据", content="测试假设"))
        item = self.w.overview()["ideas"][0]
        data = dict(
            project=self.pid,
            title="验证设计",
            hypothesis="是否有效",
            metrics="F1，AUC",
            idea_id=item["id"],
        )
        with self.assertRaises(ValueError):
            self.call("experiment", dict(data, project=self.rt.default_workspace_id))
        saved = self.call("experiment", data)
        plan = self.w.overview()["plans"][0]
        self.assertEqual(plan["idea_id"], item["id"])
        self.assertIn("F1、AUC", plan["notes"])
        self.assertFalse(plan["records"])
        self.call("record", dict(id=saved["id"], text="结果见附录"))
        self.assertEqual(self.w.overview()["plans"][0]["records"], ["结果见附录"])

    def test_pdf_ligature_offsets_and_untrusted_boxes(self):
        from scholar_rsi.services.rsi_candidate_generator import excerpt

        self.assertEqual(excerpt("a ﬂow ﬁeld end", "flow field"), (2, 10))
        self.assertIsNone(excerpt("ﬁeld and field", "field"))
        mid = self.create("A", text="删掉")
        a = self.rt.critic.repository.add_annotation(
            project_id=self.pid,
            manuscript_id=mid,
            section_key="intro",
            manuscript_version_no=1,
            source_type="PDF",
            comment="删掉",
            quote="删掉",
            status="CONFIRMED",
            provenance={"raw_annotation": {"annotation_type": "FreeText"}, "page_number": 1},
        )
        t = self.call("trace", {"id": a["id"]})
        self.assertEqual(t["anchor"], "仅定位到批注页")
        self.assertFalse(t["before"] or t["quote"])

    def test_repeated_timestamp_is_not_enough_to_merge_different_comments(self):
        from scholar_rsi.services.paper_recap import threads

        rows = [
            dict(
                id=str(i),
                source_type="PDF",
                reviewer="A",
                source_time="t",
                manuscript_id=mid,
                manuscript_version_no=v,
                comment=text,
            )
            for i, (mid, v, text) in enumerate(
                [
                    ("A", 1, "这一条意见需要补充背景"),
                    ("A", 2, "这一条意见需要补充背景 -> 补充不完整"),
                    ("A", 1, "另一个毫不相关的问题"),
                    ("B", 3, "这一条意见需要补充背景"),
                ]
            )
        ]
        mapping = threads(rows)
        self.assertEqual(mapping["1"], "0")
        self.assertEqual(len(set(mapping.values())), 3)

    def test_numbered_conflicts_in_caption_and_narrative(self):
        from scholar_rsi.services.paper_recap import figure_warnings

        cap = "Fig. 4. Accuracy for all groups. The curves show all trials. "
        self.assertEqual(len(figure_warnings(cap + "Figure 4 shows the bar chart comparison.")), 1)
        self.assertFalse(figure_warnings(cap + "Figure 5 shows the bar chart comparison."))
        self.assertFalse(figure_warnings(cap + "Figure 4 shows the curves."))
        self.assertFalse(
            figure_warnings(cap.replace("Accuracy", "(a) Accuracy") + "Figure 4 shows a bar chart.")
        )

    def test_local_cards_have_valid_refs_and_do_not_leak_into_another_paper(self):
        mid = self.create("A", text="原文")
        r = self.annotation(mid, comment="内部批注需要核对")
        q = dict(mode="study", review_ids=[r["id"]], task="本稿复盘", skill="cross-paper-lessons")
        req = self.w.prepare(q)
        item = dict(
            rule="核对结论",
            scope="实验",
            basis="比较依据不足",
            exception="假设",
            test="检查记录",
            refs=[2],
        )
        self.client.complete.return_value = json.dumps(dict(text="小结", checks=[item]))
        with self.assertRaises(ValueError):
            self.w.invoke({**q, "digest": req["digest"]})
        item["refs"] = [1]
        self.client.complete.return_value = json.dumps(dict(text="小结", checks=[item]))
        out = self.w.invoke({**q, "digest": req["digest"]})
        note = self.call(
            "saveRecap", dict(title="自查", **out, review_ids=q["review_ids"], digest=req["recapDigest"])
        )
        args = dict(memo=note["id"], index=0, version=1)
        self.assertFalse(self.lessons())
        self.assertFalse(self.rt.system_rsi.rules_for(mid))
        request = dict(**args, key="intro", task="核对", mode="recheck", skill="journal-paper")
        self.assertNotIn("内部批注", self.w.prepare(dict(request, paper=mid))["prompt"])
        with self.assertRaises(ValueError):
            self.w.prepare(dict(request, paper=self.create("B")))
        self.call("judgeCheck", dict(**args, judgement="仍有问题", note="见表"))
        self.call("save", dict(id=mid, key="intro", version=1, content="新正文"))
        with self.assertRaises(ValueError):
            self.call("judgeCheck", dict(**args, judgement="已核实", note="见表"))
        self.assertEqual(len(self.call("openRecap", note)["judgements"]), 1)
        self.assertTrue(self.call("openRecap", note)["stale"])

    def test_piecewise_endpoint_requires_one_numbered_block(self):
        from scholar_rsi.services.paper_recap import manuscript_warnings

        expr = "p(x) = {\ng(x)\nx ≤ 0\nh(x)\n0 ≤ x ≤ 1\n(7)"
        self.assertEqual(manuscript_warnings(expr)[0]["equation"], "(7)")
        self.assertFalse(manuscript_warnings(expr.replace("x ≤ 0", "x < 0")))
        self.assertFalse(manuscript_warnings(expr.replace("0 ≤ x", "0 ≤ y")))
        self.assertFalse(manuscript_warnings(expr.replace(" = {", "")))

    def test_formula_draft_scoped_to_one_paper_and_explicit_skill(self):
        mid = self.create("A", text="原文")
        key = self.annotation(mid)["id"]
        data = dict(question="任务问题", formula="T = U(S(P))", parts=[dict(symbol="S", gap="本稿缺口")])
        payload = dict(review_ids=[key], title="假设", text="待核", formula_map=data)
        payload["digest"] = self.call("recap", payload)["digest"]
        self.call("saveRecap", payload)
        self.assertTrue(self.w.detail(mid)["formula"]["draft"])
        args = dict(id=mid, version=1, plan=data)
        self.call("formula", args)
        self.assertFalse(self.w.detail(mid)["formula"]["draft"])
        with self.assertRaises(ValueError):
            self.call("formula", args)
        self.assertIsNone(self.w.detail(self.create("B"))["formula"])
        q = dict(paper=mid, key="intro", skill="formula-led-writing", task="核对")
        self.assertIn("本稿缺口", self.w.prepare(q)["prompt"])
        self.assertNotIn("本稿缺口", self.w.prepare(dict(q, skill="journal-paper"))["prompt"])
        self.assertNotIn("本稿缺口", self.w.prepare(dict(q, selection="原"))["prompt"])
        self.assertEqual(self.w.detail(mid)["part"]["content"], "原文")
        self.client.complete.assert_not_called()

    def test_formula_extraction_needs_manual_save(self):
        mid = self.create("论文", text="输入实例")
        req = dict(paper=mid, key="intro", skill="formula-led-writing", task="分析", mode="formulaDraft")
        req["digest"] = self.w.prepare(req)["digest"]
        self.client.complete.return_value = json.dumps(dict(formula="f", question="q", parts=[]))
        with self.assertRaises(ValueError):
            self.w.invoke(req)
        self.client.complete.return_value = json.dumps(
            dict(formula="f", question="q", parts=[dict(symbol="f")])
        )
        result = self.w.invoke(req)
        self.assertFalse(self.w.formula(mid))
        self.call("formula", dict(id=mid, version=1, **result))
        self.assertEqual(self.w.formula(mid)["plan"]["formula"], "f")
