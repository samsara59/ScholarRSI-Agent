"""Commands shared by the real workbench. Demo data is never imported here."""

from __future__ import annotations

import base64
import json
from pathlib import Path
import tempfile
from uuid import uuid4

from scholar_rsi.adapters.codex import (
    CodexClient,
    SkillLibrary,
    executable,
    fingerprint,
    structured_reply,
)
from scholar_rsi.services.rsi_rule_library import CHECKS
from scholar_rsi.services.paper_recap import (
    threads,
    manuscript_warnings,
    checked_cards,
    compact,
    GUIDE,
    formula_map,
)
from scholar_rsi.services.rsi_candidate_generator import (
    catalog,
    observations,
    reviews as load_reviews,
    trace,
    research_key,
    excerpt,
)
from scholar_rsi.services.system_rsi_service import wording
from scholar_rsi.storage.repositories import dumps, now_iso
from scholar_rsi.services.rsi_independent_evaluator import family, validate_sources

KINDS = {
    "DISSERTATION": ("博士论文", "dissertation-synthesis"),
    "CONFERENCE_PAPER": ("会议论文", "conference-paper"),
    "JOURNAL_ARTICLE": ("期刊论文", "journal-paper"),
}
SUMMARY = "cross-paper-lessons"


def required(data, key):
    value = data.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError("请填写必填内容")
    return value.strip()


class Workbench:
    def __init__(self, runtime, root, client=None):
        self.rt = runtime
        self.books = runtime.manuscripts
        self.skills = SkillLibrary(Path(root) / "skills")
        self.client = client or CodexClient()

    def rows(self, sql, *parameters):
        with self.rt.database.read() as conn:
            return [dict(r) for r in conn.execute(sql, parameters)]

    def projects(self, ids):
        if not isinstance(ids, list) or not set(ids) <= {p["id"] for p in self.rt.projects.list()}:
            raise ValueError("关联项目不存在")
        return list(dict.fromkeys(ids))

    def paper(self, key):
        data = self.books.get_manuscript(key)
        if not data:
            raise KeyError("稿件不存在")
        return data

    @staticmethod
    def section(paper, key):
        for row in paper["sections"]:
            if row["section_key"] == key:
                return row
        raise KeyError("章节不存在")

    def catalog(self):
        disabled = self.rt.settings.get("skills.off", [])
        return [{**s, "enabled": s["name"] not in disabled} for s in self.skills.scan().values()]

    def overview(self):
        rt = self.rt
        projects = rt.projects.list()
        papers = []
        for project in projects:
            for doc in self.books.list_manuscripts(project["id"], limit=1000):
                profile = doc["profile"]
                default = [] if project["id"] == rt.default_workspace_id else [project["id"]]
                doc["groups"] = profile.get("groups", default)
                doc["kind"], doc["skill"] = KINDS[doc["document_type"]]
                papers.append(doc)
        sources = self.rows("""SELECT id,title,project_id,doi,abstract,publication_year,status
            FROM literature_sources WHERE archived_at IS NULL ORDER BY updated_at DESC""")
        with rt.database.read() as conn:
            reviews = list(load_reviews(conn))
            topics = observations(reviews, catalog(conn))
        plans = self.rows("""SELECT id,project_id,title,hypothesis,protocol_json,status
            FROM experiment_protocols WHERE status!='ARCHIVED' ORDER BY created_at DESC""")
        history = {}
        for result in self.rows("""SELECT r.protocol_id, r.id, v.metric, v.value_text, v.unit
                FROM experiment_runs r JOIN experiment_results v ON v.run_id=r.id
                ORDER BY v.created_at"""):
            label = f"{result['metric']} = {result['value_text']} {result['unit']}".strip()
            history.setdefault(result["protocol_id"], {}).setdefault(result["id"], []).append(label)
        for plan in plans:
            raw = json.loads(plan.pop("protocol_json"))
            plan["idea_id"] = raw.get("idea_id")
            fields = [
                ("数据与划分", raw.get("dataset")),
                ("实验流程与对照", raw.get("method")),
                ("评价指标", "、".join(raw.get("metrics") or [])),
                ("备注", raw.get("notes")),
            ]
            plan["notes"] = "\n".join(f"{title}　{value}" for title, value in fields if value)
            previous = [" · ".join(v) for v in history.get(plan["id"], {}).values()]
            plan["records"] = previous + rt.settings.get("experiment." + plan["id"], [])
        return dict(
            projects=projects,
            inbox=rt.default_workspace_id,
            papers=sorted(papers, key=lambda x: x["updated_at"], reverse=True),
            kinds=KINDS,
            sourceList=sources,
            reviews=reviews,
            observations=topics,
            recaps=self.rows("""SELECT key AS id,updated_at AS saved,
               json_extract(value_json,'$.paper') AS paper,json_extract(value_json,'$.version') AS version,
               json_array_length(value_json,'$.checks') AS card_count,
               json_extract(value_json,'$.count') AS count,json_extract(value_json,'$.title') AS title
               FROM app_settings WHERE key GLOB 'lesson.recap.*' ORDER BY updated_at DESC"""),
            plans=plans,
            skills=self.catalog(),
            categories=list(CHECKS),
            lessons=rt.system_rsi.list_candidates(),
            auto=rt.settings.get("lessons.auto", True),
            last=rt.settings.get("workbench.last"),
            codex=bool(executable()),
            ideas=self.rows("""SELECT id,project_id,title,content FROM memory_items
                    WHERE category='IDEA' AND archived_at IS NULL ORDER BY created_at DESC"""),
        )

    def formula(self, mid):
        saved = self.rt.settings.get("formula." + mid)
        if saved:
            return saved
        drafts = self.rows(
            """SELECT value_json FROM app_settings WHERE key GLOB 'lesson.recap.*'
                     AND json_extract(value_json,'$.paper')=? AND json_type(value_json,'$.formula_map')='object'
                     ORDER BY updated_at DESC LIMIT 1""",
            mid,
        )
        if not drafts:
            return None
        note = json.loads(drafts[0]["value_json"])
        return dict(plan=note["formula_map"], draft=True, version=note["version"])

    def detail(self, paper_id, key=None):
        paper = self.paper(paper_id)
        if not paper["sections"]:
            raise ValueError("稿件缺少章节")
        part = self.section(paper, key) if key else paper["sections"][0]
        key = part["section_key"]
        versions = self.books.list_section_versions(paper_id, key)
        return dict(
            paper=paper,
            part=part,
            versions=versions,
            links=self.books.list_evidence_links(paper_id, part["id"]),
            rules=self.rt.system_rsi.rules_for(paper_id),
            formula=self.formula(paper_id),
            warnings=manuscript_warnings(part["content"])
            if self.rt.settings.get("lessons.auto", True)
            and SUMMARY not in self.rt.settings.get("skills.off", [])
            else [],
        )

    def change_paper(self, action, d):
        book = self.paper(d["id"])
        mid = book["id"]
        profile = book["profile"]
        if action == "profile":
            if "groups" in d:
                profile["groups"] = self.projects(d["groups"])
            if "family" in d:
                profile["family"] = d["family"].strip()
            if "plan" in d:
                if profile.get("plan") != d["plan"] or d["venue"] != book["target_venue"]:
                    profile["checks"] = []
                profile["plan"] = d["plan"]
                book["target_venue"] = d["venue"]
            if "checks" in d:
                profile["checks"] = d["checks"]
            for field in ("research_question", "contributions", "reuse", "gaps"):
                if field in d:
                    profile[field] = str(d[field])[:12000]
            if "mapping" in d:
                for key, target in d["mapping"].items():
                    self.section(book, key)
                    if (
                        book["document_type"] != "DISSERTATION"
                        or self.paper(target)["document_type"] == "DISSERTATION"
                    ):
                        raise ValueError("章节来源应为会议或期刊论文")
                profile["mapping"] = d["mapping"]
            updated = self.books.update_profile(mid, profile=profile, target_venue=book["target_venue"])
            if any(k in d for k in ("groups", "family", "mapping")):
                self.observe(book)
            return updated
        if action == "addSection":
            return self.books.repository.ensure_section(mid, "s" + uuid4().hex, required(d, "title"))
        part = self.section(book, d["key"])
        if action == "save":
            content = required(d, "content")
            if content == part["content"]:
                raise ValueError("正文没有变化")
            saved = self.books.save_section_version(
                mid,
                part["section_key"],
                content,
                expected_version=int(d["version"]),
                change_reason=d.get("reason") or "手动修订",
            )
            self.rt.settings.set("workbench.last", [mid, part["section_key"]])
            return saved
        if action == "review":
            if int(d["version"]) != book["current_version_no"]:
                raise ValueError("稿件版本已变化，请刷新后再记录意见")
            quote = d.get("quote", "").strip()
            if quote and quote not in part["content"]:
                raise ValueError("引用文字未在本节中找到，请核对原文")
            item = self.rt.critic.repository.add_annotation(
                project_id=book["project_id"],
                manuscript_id=mid,
                section_id=part["id"],
                section_key=part["section_key"],
                source_locator=part["title"],
                manuscript_version_no=book["current_version_no"],
                status="CONFIRMED",
                comment=required(d, "comment"),
                quote=quote,
                category=d.get("category") or "OTHER",
                provenance={
                    "reviewer": d.get("reviewer", "").strip()[:160],
                    "round": d.get("round", "").strip()[:80],
                },
            )
            self.observe(book)
            return item
        raise ValueError("未知稿件操作")

    def observe(self, book):
        groups = book["profile"].get("groups", [book["project_id"]])
        for group in groups or [self.rt.default_workspace_id]:
            self.rt.orchestrator.autonomous_scheduler_tick(group)

    def source(self, source_id):
        record = self.rt.literature.repository.get_source(source_id)
        if not record:
            raise KeyError("文献不存在")
        return {
            "title": record["title"],
            "doi": record.get("doi", ""),
            "sections": self.rt.literature.list_sections(source_id),
        }

    def import_source(self, d, *, annotations=False):
        filename = Path(d["name"]).name
        if not filename or filename in (".", "..") or ":" in filename or "\\" in filename:
            raise ValueError("文件名无效")
        raw = base64.b64decode(d["data"], validate=True)
        if not raw or len(raw) > 28 * 1024**2:
            raise ValueError("请选择 28 MB 以内的非空文件")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / filename
            path.write_bytes(raw)
            if annotations:
                if path.suffix.lower() not in (".pdf", ".docx"):
                    raise ValueError("请选择带有批注的 PDF 或 DOCX")
                book = self.paper(d["id"])
                version = int(d["version"])
                if version < 1 or version != book["current_version_no"]:
                    raise ValueError("请先保存稿件并刷新后再导入批注")
                self.section(book, d["key"])
                batch = self.rt.critic.import_annotation_file(
                    path,
                    project_id=book["project_id"],
                    manuscript_id=book["id"],
                    section_key=d["key"],
                    version_no=version,
                    retain_path=False,
                )
                return {k: batch[k] for k in ("imported_count", "duplicate_count")}
            project = self.projects([d["project"]])[0]
            record = self.rt.literature.import_file(path, project, title=Path(filename).stem)
        key = record.get("source_id") or record["id"]
        self.rt.literature.parse_source(key)
        return {"id": key}

    def research_source(self, item):
        if item.get("kind") == "reading":
            ref = self.source(item["id"])
            row = next((s for s in ref["sections"] if s["id"] == item["section"]), None)
            if not row:
                raise ValueError("请选择范文中的具体段落")
            with self.rt.database.read() as conn:
                books = catalog(conn)
                ids = {r["manuscript_id"] for r in load_reviews(conn) if r["document_id"] == item["id"]}
                if len(ids) > 1:
                    raise ValueError("文献与多篇稿件有关联，请核对研究归属")
                identity = family(books[next(iter(ids))]) if ids else family(ref)
            return dict(
                kind="reading",
                id=item["id"],
                family=identity,
                title=ref["title"],
                locator=row.get("heading") or str(row["section_index"]),
                page=row.get("page_start"),
                section_id=row["id"],
                text=row["content"][:4000],
            )
        doc = self.paper(item["id"])
        part = self.section(doc, item["section"])
        versions = self.books.list_section_versions(doc["id"], part["section_key"])
        previous = next((s for s in versions if s["version_no"] == part["current_version_no"] - 1), None)
        comments = self.rows(
            """SELECT comment FROM mentor_annotations WHERE manuscript_id=?
            AND section_key=? AND status IN ('CONFIRMED','RESOLVED') ORDER BY created_at DESC LIMIT 3""",
            doc["id"],
            part["section_key"],
        )
        if not part["content"].strip():
            raise ValueError("所选章节还没有正文")
        with self.rt.database.read() as conn:
            identity = research_key(catalog(conn), doc["id"], part["section_key"])
        return dict(
            kind="revision",
            id=part["id"],
            paper=doc["id"],
            family=identity,
            key=part["section_key"],
            title=doc["title"],
            locator=part["title"],
            version=part["current_version_no"],
            before=previous["content"][:3000] if previous else "",
            text=part["content"][:4000],
            comments=[r["comment"][:600] for r in comments],
        )

    def verify_annotation(self, d):
        repo = self.rt.critic.repository
        ann = repo.get_annotation(d["id"])
        if not ann or ann["source_type"] not in ("PDF", "DOCX") or ann["status"] != "PENDING":
            raise ValueError("该批注不在待核实列表")
        status = d["status"]
        if status not in ("REJECTED", "CONFIRMED"):
            raise ValueError("请选择是否确认意见")
        version = int(d["version"])
        section = d["key"]
        mid = ann["manuscript_id"]
        changes = {"status": status, "updated_at": now_iso()}
        if status == "CONFIRMED":
            self.dispatch("snapshot", dict(id=mid, key=section, version=version))
            if (section, version) != (ann["section_key"], ann["manuscript_version_no"]):
                original = {
                    k: ann[k]
                    for k in (
                        "section_key",
                        "manuscript_version_no",
                        "paragraph_index",
                        "paragraph_locator",
                    )
                }
                changes.update(
                    section_key=section,
                    section_id=self.section(self.paper(mid), section)["id"],
                    manuscript_version_no=version,
                    paragraph_index=None,
                    paragraph_locator="",
                    provenance_json=dumps(
                        {**ann["provenance"], "imported_anchor": original, "anchor_status": "MANUAL"}
                    ),
                )
        with self.rt.database.transaction() as conn:
            columns = ", ".join(f"{key}=?" for key in changes)
            result = conn.execute(
                f"UPDATE mentor_annotations SET {columns} WHERE id=? AND status='PENDING'",
                [*changes.values(), ann["id"]],
            )
            if result.rowcount != 1:
                raise ValueError("批注已经处理，请刷新")
        return {}

    def align(self, d):
        row = self.traces([d["id"]])[0]
        part = self.dispatch("snapshot", dict(id=row["paper"], key=row["key"], version=row["version"]))
        quote = d["quote"].strip()
        if quote and (quote not in part["content"] or not excerpt(part["content"], quote)):
            raise ValueError("引文必须能在所标版本中唯一定位，请直接复制原句，必要时多选几字")
        self.rt.settings.set("lesson.anchor." + row["id"], quote)
        return {}

    def traces(self, ids):
        if not ids or not isinstance(ids, list):
            raise ValueError("请先选择评审意见")
        with self.rt.database.read() as conn:
            books = catalog(conn)
            rows = {r["id"]: r for r in load_reviews(conn)}
            links = threads(rows.values())
            snapshots = {}
            result = []
            for key in dict.fromkeys(ids):
                row = rows[key]
                if links.get(key, key) != key:
                    row["thread"] = links[key]
                result.append(trace(conn, row, books, snapshots))
            return result

    def classify(self, d):
        topics = d.get("topics")
        if topics is None:
            if not isinstance(d.get("ids"), list):
                raise ValueError("请选择意见")
            topics = {key: d["topic"] for key in d["ids"]}
        if not isinstance(topics, dict) or not topics:
            raise ValueError("请选择要归类的意见")
        with self.rt.database.transaction() as conn:
            items = {r["id"]: r for r in load_reviews(conn)}
            for key, topic in topics.items():
                topic = topic.strip()
                if len(topic) > 40 or topic == "待归类":
                    raise ValueError("请给出 40 字以内的具体主题")
                row = items[key]
                if row["status"] not in ("CONFIRMED", "RESOLVED") or row["source_type"] not in (
                    "HUMAN",
                    "PDF",
                    "DOCX",
                ):
                    raise ValueError("只有已确认的人工或文档意见可以归类")
                conn.execute(
                    """INSERT INTO app_settings(key,value_json,updated_at) VALUES (?,?,?)
                    ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json,updated_at=excluded.updated_at""",
                    ("lesson.topic." + key, dumps(topic), now_iso()),
                )
        self.scan_reviews()

    def recap(self, ids):
        """A local, single-manuscript report. Counts do not imply that an issue was fixed."""
        rows = self.traces(ids)
        if not all(r["topic"] for r in rows) or len({r["paper"] for r in rows}) != 1:
            raise ValueError("请选择同一篇稿件中可参与复盘的已确认意见")
        book = self.paper(rows[0]["paper"])
        version = book["current_version_no"]
        included = {r["key"] for r in rows}
        warnings = [
            x
            for part in book["sections"]
            if part["section_key"] in included
            for x in manuscript_warnings(part["content"])
        ]
        return dict(
            paper=rows[0]["paper"],
            version=version,
            digest=fingerprint(dumps([version, rows])),
            observations=rows,
            warnings=warnings,
        )

    def save_recap(self, d):
        report = self.recap(d["review_ids"])
        if report["digest"] != d["digest"]:
            raise ValueError("复盘依据已变化，请重新核对")
        rows = report.pop("observations")
        title = required(d, "title")
        text = required(d, "text")
        if len(title) > 115 or len(text) > 32000:
            raise ValueError("标题限 115 字，笔记限 32,000 字")
        comments = d.get("interpretations", [])
        if (
            not isinstance(comments, list)
            or (comments and len(comments) != len(rows))
            or any(not isinstance(c, str) or len(c) > 500 for c in comments)
        ):
            raise ValueError("逐条解读应与所选意见一一对应")
        key = "lesson.recap." + str(uuid4())
        self.rt.settings.set(
            key,
            dict(
                **report,
                title=title,
                text=text,
                count=len(rows),
                review_ids=[r["id"] for r in rows],
                checks=checked_cards(d.get("checks", []), len(rows)),
                interpretations=comments,
                formula_map=formula_map(d["formula_map"]) if d.get("formula_map") else None,
            ),
        )
        return dict(id=key)

    def memo(self, key):
        if not isinstance(key, str) or not key.startswith("lesson.recap."):
            raise ValueError("笔记不存在")
        note = self.rt.settings.get(key)
        if not note:
            raise ValueError("笔记不存在")
        return note

    def recap_check(self, d):
        memo = self.memo(d["memo"])
        index = d["index"]
        if type(index) is not int or not 0 <= index < len(memo.get("checks", [])):
            raise ValueError("检查项不存在")
        paper = self.paper(memo["paper"])
        if d["version"] != paper["current_version_no"]:
            raise ValueError("正文已变化，请重新核对")
        return memo, paper, memo["checks"][index]

    def judge_check(self, d):
        memo, book, _ = self.recap_check(d)
        judgement = d["judgement"]
        if judgement not in ("已核实", "仍有问题", "不适用"):
            raise ValueError("请选择核对结果")
        note = required(d, "note")
        if len(note) > 2000:
            raise ValueError("反馈最多 2000 字")
        memo.setdefault("judgements", []).append(
            dict(
                index=d["index"],
                version=book["current_version_no"],
                judgement=judgement,
                note=note,
                time=now_iso(),
            )
        )
        self.rt.settings.set(d["memo"], memo)
        return {}

    def lesson_materials(self, d):
        if d.get("mode") == "topics":
            keys = d["review_ids"]
            if not isinstance(keys, list) or not 1 <= len(keys) <= 30 or len(keys) != len(set(keys)):
                raise ValueError("每次请选择 1 至 30 条意见")
            with self.rt.database.read() as conn:
                eligible = {r["id"]: r for r in load_reviews(conn) if r["topic"] and not r["accepted"]}
            if not set(keys) <= eligible.keys():
                raise ValueError("部分意见已处理，请刷新")
            return dict(categories=list(CHECKS), comments=[eligible[key]["comment"] for key in keys])
        if d.get("mode") == "recap":
            if len(d["review_ids"]) > 30:
                raise ValueError("每次复盘最多选择 30 条意见")
            report = self.recap(d["review_ids"])
            return {"observations": report["observations"], "version": report["version"]}
        if d.get("lesson"):
            item = self.rt.system_rsi.get(d["lesson"])
            if item["status"] not in ("DRAFT", "APPROVED") or item["invalid"]:
                raise ValueError("当前经验无法修订")
            c = item["change"]
            sources = self.traces([s["id"] for s in c["sources"]]) if c.get("topic") else c["sources"]
            return {
                "sources": sources,
                "previous": wording(c),
                "feedback": c["feedback"],
                "edition": c["edition"],
                "status": item["status"],
                "pending": c.get("pending"),
            }
        sources = [self.research_source(s) for s in d["sources"]]
        validate_sources(sources)
        return {"sources": sources}

    def prepare(self, d):
        name = d["skill"]
        skill = self.skills.scan().get(name)
        if not skill or name in self.rt.settings.get("skills.off", []):
            raise ValueError("技能缺失或已停用，请到技能库检查")
        is_summary = name == SUMMARY
        inputs = {}
        if d.get("mode") == "study":
            ids = d["review_ids"]
            if (
                not is_summary
                or not isinstance(ids, list)
                or not 1 <= len(ids) <= 200
                or len(set(ids)) != len(ids)
            ):
                raise ValueError("请选择同一篇论文的 1 至 200 条不同意见")
            report = self.recap(ids)
            inputs = compact(report)
        elif d.get("mode") == "recheck":
            memo, book, card = self.recap_check(d)
            if name != KINDS[book["document_type"]][1] or book["id"] != d["paper"]:
                raise ValueError("单篇建议仅可用于来源稿件和匹配的技能")
            section = self.section(book, d["key"])
            inputs = dict(
                section=section["title"],
                version=book["current_version_no"],
                text=section["content"],
                check=wording(card),
            )
        elif is_summary:
            inputs = self.lesson_materials(d)
        elif d.get("paper"):
            book = self.paper(d["paper"])
            part = self.section(book, d["key"])
            inputs.update(
                title=book["title"],
                section=part["title"],
                version=part["current_version_no"],
                text=part["content"],
                venue=book["target_venue"],
                plan=book["profile"].get("plan", ""),
                rules=self.rt.system_rsi.rules_for(book["id"]),
            )
            if name == "formula-led-writing" and not d.get("selection"):
                inputs["formula_plan"] = self.formula(book["id"])
                inputs["local_checks"] = manuscript_warnings(inputs["text"])
            if d.get("trial"):
                chosen = [r for r in inputs["rules"] if r["id"] == d["trial"]]
                if not chosen or chosen[0]["edition"] != d.get("edition"):
                    raise ValueError("此项经验已变更或未授权用于当前稿件")
                inputs["rules"] = chosen
                inputs["manuscript_version"] = book["current_version_no"]
                if d.get("version") != book["current_version_no"]:
                    raise ValueError("稿件已变更，请刷新后重新核查")
            if d.get("selection"):
                if d["selection"] not in part["content"] or d.get("mode") == "rewrite":
                    raise ValueError("选区已变化，或当前操作需要完整章节")
                inputs.update(text=d["selection"], range="仅所选文字")
            if d.get("outline"):
                if book["document_type"] != "DISSERTATION":
                    raise ValueError("请选择博士论文")
                profile = book["profile"]
                inputs["research"] = {
                    k: profile.get(k, "")
                    for k in ("research_question", "contributions", "reuse", "gaps")
                }
                inputs["chapters"] = [
                    dict(
                        title=sec["title"],
                        version=sec["current_version_no"],
                        excerpt=sec["content"][:1600],
                        source=profile.get("mapping", {}).get(sec["section_key"]),
                    )
                    for sec in book["sections"]
                ]
        if d.get("trial") and (is_summary or not d.get("paper") or d.get("mode") == "rewrite"):
            raise ValueError("请选择稿件及具体检查项")
        if d.get("evidence"):
            inputs["evidence"] = d["evidence"]
        task = required(d, "task")
        mode = d.get("mode", "ask")
        system = "按照以下工作流处理用户指定的科研任务。\n" + skill["text"]
        if mode == "formulaDraft":
            if name != "formula-led-writing" or not d.get("paper") or d.get("selection"):
                raise ValueError("请从稿件中选择章节和主公式技能")
            system += """
请将当前章节整理成可编辑提纲。只返回 JSON 对象
{"question":"研究问题","formula":"主公式","legend":"符号、来源及对应原式编号","baseline":"最近基线及保持不变的条件",
"parts":[{"symbol":"修改的项或算子","gap":"引言的具体缺口","change":"方法变动",
"proof":"能证明的命题与前提","experiment":"最小对照及反证","evidence":"已有证据及缺失项"}]}。
材料不足的字段留空，禁止编造已有结果或给自拟公式编造原式编号。
没有适用的主公式或无法判定研究问题时只返回 {"error":"原因"}。
"""
        elif mode == "study":
            system += GUIDE
        elif mode == "recheck":
            system += "\n仅依据指定检查项和当前章节核查，给出原文位置、反例和不能判断的部分。请勿自动判定问题已经解决。"
        elif is_summary and mode == "topics":
            system += '\n本次仅为意见建议主题，按输入顺序只输出一个 JSON 对象 {"topics":["主题一","主题二"]}。每条对应一个字符串，优先使用提供的类别，也可提出简短新主题。依据不足用空字符串，不总结跨篇经验。'
        elif is_summary and mode == "recap":
            system += "\n仅作单篇复盘，按版本、位置与评审意见列出修改、反例和未解问题。明确无法定位的原文，不推断已解决，不产生跨论文规则。"
        elif is_summary:
            system += (
                "\n只输出 JSON 对象，四个字符串字段 rule、scope、exception、test。"
                "分别填写具体检查动作、适用范围、反例和独立验证方法。"
                "修正误报时缩小适用范围，修正遗漏时补上触发条件。不得复制原文、导师原话或内部标识。"
                "不同版本不能算独立证据。若依据不足则仅返回含 error 字段的对象。"
            )
        elif d.get("trial"):
            system += "\n只核对所选的一条检查提醒。先说明适用性和例外，再引用本节原句列出支持、反例与无法核实的部分。供人工验证，不代为登记命中。"
        elif mode == "rewrite":
            system += "\n仅返回修订后的完整本节正文，保持原文语言和引文，禁止增造实验与引用。"
        prompt = json.dumps({"task": task, "materials": inputs}, ensure_ascii=False, indent=2)
        request = dict(system=system, prompt=prompt, digest=fingerprint(system + "\n" + prompt))
        if mode == "study":
            if len((system + prompt).encode()) > 198000:
                raise ValueError("复盘内容过长，请改为按主题选取较少的意见")
            request["recapDigest"] = report["digest"]
        if is_summary and mode == "recap":
            request["recapDigest"] = fingerprint(dumps([inputs["version"], inputs["observations"]]))
        return request

    def invoke(self, d):
        request = self.prepare(d)
        if d.get("digest") != request["digest"]:
            raise ValueError("技能、正文或经验已变化，请重新预览后确认")
        text = self.client.complete(system=request["system"], prompt=request["prompt"])
        if self.prepare(d)["digest"] != request["digest"]:
            raise ValueError("等待回复期间材料或授权已变化，请重新预览")
        if d.get("mode") == "formulaDraft":
            proposal = structured_reply(text)
            if proposal.get("error"):
                raise ValueError(str(proposal["error"])[:500])
            return {"plan": formula_map(proposal)}
        if d["skill"] == SUMMARY and d.get("mode") != "recap":
            proposal = structured_reply(text)
            if proposal.get("error"):
                raise ValueError(str(proposal["error"])[:500])
            inputs = json.loads(request["prompt"])["materials"]
            if d.get("mode") == "study":
                return dict(
                    text=required(proposal, "text"),
                    checks=checked_cards(proposal.get("checks"), len(inputs["observations"])),
                )
            if d.get("mode") == "topics":
                topics = proposal.get("topics")
                if (
                    not isinstance(topics, list)
                    or len(topics) != len(d["review_ids"])
                    or any(not isinstance(t, str) or len(t) > 40 for t in topics)
                ):
                    raise ValueError("主题建议与选定意见不对应，请重试")
                return dict(topics=[t.strip() if t.strip() != "待归类" else "" for t in topics])
            if d.get("lesson"):
                return dict(fields=wording(proposal), lesson=d["lesson"], edition=inputs["edition"])
            return self.rt.orchestrator.propose(inputs["sources"], wording(proposal))
        return {"text": text}

    def scan_reviews(self):
        for project in self.rt.projects.list():
            self.rt.orchestrator.autonomous_scheduler_tick(project["id"])

    def dispatch(self, action, d):
        rt = self.rt
        if action == "scan":
            if not rt.settings.get("lessons.auto", True) or SUMMARY in rt.settings.get("skills.off", []):
                raise ValueError("自动进化或技能已暂停")
            before = len(rt.system_rsi.list_candidates())
            self.scan_reviews()
            return {"added": len(rt.system_rsi.list_candidates()) - before}
        if action == "formula":
            book = self.paper(d["id"])
            current = self.formula(book["id"])
            if d.get("rev") != (current or {}).get("rev") or d["version"] != book["current_version_no"]:
                raise ValueError("正文或提纲已变化，请先刷新")
            plan = formula_map(d["plan"])
            rt.settings.set(
                "formula." + book["id"],
                dict(plan=plan, draft=False, version=d["version"], rev=uuid4().hex),
            )
            return {}
        if action == "classify":
            self.classify(d)
            return {}
        if action == "recap":
            report = self.recap(d["review_ids"])
            report["observations"] = [
                {
                    k: r.get(k)
                    for k in (
                        "id",
                        "version",
                        "next_version",
                        "anchor",
                        "topic",
                        "thread",
                        "anchor_mode",
                        "comparison_version",
                        "last_seen",
                    )
                }
                for r in report["observations"]
            ]
            return report
        if action == "saveRecap":
            return self.save_recap(d)
        if action == "judgeCheck":
            return self.judge_check(d)
        if action == "openRecap":
            memo = self.memo(d["id"])
            try:
                stale = self.recap(memo["review_ids"])["digest"] != memo["digest"]
            except (KeyError, ValueError):
                stale = True
            return {**memo, "stale": stale}
        if action == "importReviews":
            return self.import_source(d, annotations=True)
        if action == "verify":
            return self.verify_annotation(d)
        if action == "align":
            return self.align(d)
        if action == "trace":
            return self.traces([d["id"]])[0]
        if action == "snapshot":
            rows = self.rows(
                "SELECT snapshot_json FROM manuscript_versions WHERE manuscript_id=? AND version_no=?",
                d["id"],
                int(d["version"]),
            )
            if not rows:
                raise ValueError("找不到对应稿件版本")
            return self.section(json.loads(rows[0]["snapshot_json"]), d["key"])
        if action == "state":
            return self.overview()
        if action == "project":
            if d.get("id"):
                return rt.rename_project(d["id"], required(d, "title"), d.get("goal", ""))
            return rt.create_project(required(d, "title"), d.get("goal", ""), activate=False)
        if action == "new":
            kind = d["type"]
            if kind not in KINDS:
                raise ValueError("稿件类型无效")
            groups = self.projects(d.get("groups", []))
            book = self.books.create_manuscript(
                project_id=groups[0] if groups else rt.default_workspace_id,
                title=required(d, "title"),
                document_type=kind,
                target_venue=d.get("venue", ""),
                profile={"groups": groups, "family": d.get("family", "")},
                sections=[{"key": "intro", "title": d.get("chapter") or "引言"}],
            )
            if d.get("text", "").strip():
                self.change_paper(
                    "save", dict(id=book["id"], key="intro", content=d["text"], version=0, reason="初稿")
                )
            return dict(id=book["id"])
        if action == "detail":
            return self.detail(d["id"], d.get("key"))
        if action in ("save", "addSection", "profile", "review"):
            return self.change_paper(action, d)
        if action == "export":
            return {"text": self.books.export_markdown(d["id"])}
        if action == "reply":
            ann = rt.critic.repository.get_annotation(d["id"])
            if not ann:
                raise KeyError("评审意见不存在")
            if ann["status"] in ("PENDING", "REJECTED"):
                raise ValueError("请先核实这条评审意见")
            version = self.paper(ann["manuscript_id"])["current_version_no"]
            if version != int(d["version"]):
                raise ValueError("正文已变化，请重新核对回复位置")
            key = "reply." + d["id"]
            prior = rt.settings.get(key)
            history = []
            if prior:
                history = prior.pop("history", []) + [prior]
            rt.settings.set(
                key,
                dict(
                    text=required(d, "text"),
                    version=version,
                    checked=d.get("checked") is True,
                    round=d.get("round", "")[:80],
                    decision=d.get("decision", "")[:1200],
                    history=history,
                ),
            )
        elif action == "import":
            return self.import_source(d)
        elif action == "source":
            return self.source(d["id"])
        elif action == "idea":
            return rt.add_memory(
                scope="PROJECT",
                project_id=self.projects([d["project"]])[0],
                category="IDEA",
                title=required(d, "title"),
                content=required(d, "content"),
            )
        elif action == "experiment":
            project = self.projects([d["project"]])[0]
            if d.get("idea_id") and not self.rows(
                """SELECT id FROM memory_items WHERE id=?
                    AND project_id=? AND category='IDEA' AND archived_at IS NULL""",
                d["idea_id"],
                project,
            ):
                raise ValueError("请在原选题所在项目中创建实验方案")
            return rt.experiments.create_protocol(
                project,
                {
                    "name": required(d, "title"),
                    "hypothesis": required(d, "hypothesis"),
                    "notes": d.get("notes", ""),
                    "idea_id": d.get("idea_id"),
                    "dataset": d.get("dataset", ""),
                    "method": d.get("method", ""),
                    "metrics": d.get("metrics", ""),
                },
            )
        elif action == "record":
            if not rt.experiments.get_protocol(d["id"]):
                raise KeyError("实验不存在")
            key = "experiment." + d["id"]
            rt.settings.set(key, rt.settings.get(key, []) + [required(d, "text")])
        elif action == "skill":
            off = set(rt.settings.get("skills.off", []))
            (off.discard if d["enabled"] else off.add)(d["name"])
            rt.settings.set("skills.off", sorted(off))
            if d["name"] == SUMMARY and d["enabled"]:
                self.scan_reviews()
        elif action == "auto":
            rt.settings.set("lessons.auto", d["enabled"] is True)
            if d["enabled"] is True:
                self.scan_reviews()
        elif action == "decision":
            options = d.get("options", {}).copy()
            options["automatic"] = bool(
                rt.settings.get("lessons.auto", True)
                and SUMMARY not in rt.settings.get("skills.off", [])
            )
            return rt.system_rsi.decide(d["id"], d["event"], **options)
        elif action == "preview":
            return self.prepare(d)
        elif action == "invoke":
            return self.invoke(d)
        else:
            raise ValueError("未知请求")
        return {}
