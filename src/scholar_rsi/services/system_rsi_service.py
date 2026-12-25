"""Versioned, user-approved guidance. Model suggestions never change active rules."""

from __future__ import annotations

from uuid import uuid4

from scholar_rsi.storage.system_rsi_repository import SystemRSIRepository, now
from .rsi_candidate_generator import catalog, collect, research_key, reviews, memberships
from .rsi_independent_evaluator import family, validate_sources

FIELDS = ("rule", "scope", "exception", "test")


def wording(values):
    result = {}
    for k in FIELDS:
        value = values.get(k)
        if not isinstance(value, str) or not value.strip() or len(value) > 2000:
            raise ValueError("检查动作、适用范围、例外与验证方法均需填写，每项最多 2000 字")
        result[k] = value.strip()
    return result


def context(conn):
    books = catalog(conn)
    annotations = {r["id"]: r for r in reviews(conn)}
    inbox = conn.execute(
        "SELECT id FROM projects WHERE slug LIKE 'default-research-inbox-%' LIMIT 1"
    ).fetchone()
    return books, annotations, inbox[0] if inbox else None


def assess(item, ctx):
    """Recheck provenance, family identity and project scope even while discovery is paused."""
    books, annotations, inbox = ctx
    c = item["change"]
    c.setdefault("edition", 1)
    c.setdefault("history", [])
    c.setdefault("pending", None)
    c.setdefault("learned", [])
    if c.get("origin") == "本地自动归纳":
        c.setdefault("topic", c["scope"])
    excluded = set()
    source_families = set()
    invalid = ""
    for s in c["sources"]:
        mid = s.get("paper")
        identity = s["family"]
        if mid:
            if mid not in books:
                invalid = "来源稿件已失效"
            else:
                try:
                    identity = research_key(books, mid, s.get("key", ""))
                except ValueError:
                    invalid = "来源研究名称待核实"
                if c.get("topic"):
                    r = annotations.get(s["id"])
                    if not r or not r["accepted"] or r["topic"] != c["topic"]:
                        invalid = "原意见已撤销或更改分类"
                    elif item["project_id"] not in memberships(books[mid], inbox):
                        invalid = "来源稿件已移出该项目"
        source_families.add(identity)
        excluded.update((identity, s["family"]))
    if len(source_families) < 2:
        invalid = "来源已合并为同一研究"
    elif len(source_families) != len(c["sources"]):
        invalid = "部分来源属于同一研究，请重新检查"
    item["invalid"] = invalid
    training = c["sources"] + c["learned"]
    used = {s.get("paper") for s in training}
    excluded.update(s.get("family") for s in training)
    for key in used:
        if key in books:
            try:
                excluded.add(family(books[key]))
            except ValueError:
                pass
    latest = {}
    for f in c["feedback"]:
        key = f["paper"]
        if key not in books:
            continue
        try:
            identity = family(books[key])
        except ValueError:
            continue
        if (
            independent(books, key, used, excluded)
            and f["independent"]
            and f.get("family") not in excluded
        ):
            latest[identity] = f["verdict"]
    item["validation"] = {v: list(latest.values()).count(v) for v in ("命中", "误报", "遗漏")}
    return used, excluded


def independent(books, key, used, excluded):
    doc = books[key]
    related = set(doc["profile"].get("mapping", {}).values())
    return not (
        key in used
        or family(doc) in excluded
        or related & used
        or any(family(books[x]) in excluded for x in related if x in books)
    )


def correction(c, verdict, condition):
    """Keep private evidence notes out of text that can be applied to another project."""
    proposal = {k: c[k] for k in FIELDS}
    if verdict == "误报":
        proposal["exception"] += "\n" + (
            condition or "先核实本段是否确实提出该主张，背景转述不直接触发提醒。"
        )
    else:
        proposal["scope"] += "\n" + (condition or "补查图表、附录与正文中未直接陈述的相关主张。")
    proposal["test"] = "选取未参与修订的新稿，分别检查应提醒和应跳过的段落，记录命中、误报与遗漏。"
    return proposal


class SystemRSIService:
    def __init__(self, database):
        self.repository = SystemRSIRepository(database)

    def list_candidates(self, project_id=None):
        items = [
            r for r in self.repository.lessons() if project_id is None or r["project_id"] == project_id
        ]
        if items:
            with self.repository.db.read() as conn:
                ctx = context(conn)
                for item in items:
                    assess(item, ctx)
        return items

    def get(self, key):
        item = next((v for v in self.list_candidates() if v["id"] == key), None)
        if not item:
            raise KeyError("经验不存在")
        return item

    def list_evaluations(self, candidate_id):
        return self.repository.list_evaluations(candidate_id)

    def observe(self, project_id, inbox=None):
        return collect(self.repository.db, project_id, inbox)

    def register_candidate(self, project_id, sources, proposal, *, origin, run_id, topic=None):
        validate_sources(sources)
        fields = wording(proposal)
        previous = self.by_run(run_id)
        if previous:
            return previous
        change = dict(
            **fields,
            sources=sources,
            origin=origin,
            run_id=run_id,
            topic=topic,
            targets=[],
            feedback=[],
            confirmed_by=None,
            edition=1,
            history=[],
            learned=[],
            pending=None,
        )
        return self.repository.register_candidate(
            project_id=project_id,
            candidate_type="POLICY",
            target_key="paper.lesson",
            baseline_version="",
            candidate_version=run_id,
            change=change,
            rationale=origin,
        )

    def by_run(self, run_id):
        return next((c for c in self.repository.lessons() if c["candidate_version"] == run_id), None)

    def rules_for(self, paper_id):
        return [
            dict(
                id=r["id"],
                edition=r["change"]["edition"],
                **{k: r["change"][k] for k in ("rule", "scope", "exception")},
            )
            for r in self.list_candidates()
            if r["status"] == "APPROVED" and not r["invalid"] and paper_id in r["change"]["targets"]
        ]

    def decide(
        self,
        candidate_id,
        action,
        *,
        targets=(),
        paper="",
        verdict="",
        note="",
        condition="",
        rule=None,
        fields=None,
        edition=None,
        version=None,
        proposal_id=None,
        restore=None,
        automatic=True,
        origin="手动修订",
    ):
        def update(item, conn):
            c, state = item["change"], item["status"]
            ctx = context(conn)
            books = ctx[0]
            used, excluded = assess(item, ctx)
            current = c["edition"]
            if edition is not None and current != edition:
                raise ValueError("经验版本已变化，请重新打开")
            if item["invalid"] and action not in ("reject", "revoke", "discard"):
                raise ValueError(item["invalid"] + "，请重新核实依据")
            if action == "reject" and state == "DRAFT":
                item["status"] = "REJECTED"
            elif action == "approve" and state == "DRAFT":
                validate_sources(c["sources"])
                values = wording(fields or c)
                if rule is not None:
                    values = wording({**values, "rule": rule})
                c.update(values, confirmed_by="本人", confirmed_at=now())
                item["status"] = "APPROVED"
            elif state != "APPROVED":
                raise ValueError("经验状态已变化，请刷新")
            elif action == "revoke":
                item["status"] = "ROLLED_BACK"
                c.update(targets=[], pending=None)
            elif action == "apply":
                if not isinstance(targets, list) or not set(targets) <= books.keys():
                    raise ValueError("请明确选择有效稿件")
                c["targets"] = sorted(set(targets))
            elif action == "feedback":
                if (
                    paper not in c["targets"]
                    or paper not in books
                    or verdict not in ("命中", "误报", "遗漏")
                ):
                    raise ValueError("只接受已授权稿件的反馈")
                ver = books[paper]["current_version_no"]
                if version is not None and ver != version:
                    raise ValueError("稿件已修改，请针对新版本重新核对")
                if any(f["paper"] == paper and f["version"] == ver for f in c["feedback"]):
                    raise ValueError("此稿件版本已经记录反馈，请在修订后再次验证")
                if len(condition) > 500 or len(note) > 2000:
                    raise ValueError("条件限 500 字，反馈依据限 2000 字")
                record = dict(
                    paper=paper,
                    version=ver,
                    family=family(books[paper]),
                    independent=independent(books, paper, used, excluded),
                    edition=current,
                    verdict=verdict,
                    note=note,
                    condition=condition.strip(),
                    time=now(),
                )
                c["feedback"].append(record)
                if verdict != "命中":
                    c["targets"].remove(paper)
                    pending = c["pending"]
                    if automatic and (not pending or pending.get("from_feedback")):
                        base = pending["fields"] if pending else c
                        proposal = correction(base, verdict, condition.strip())
                        c["pending"] = dict(
                            id=str(uuid4()),
                            origin="多条反馈" if pending else verdict + "反馈",
                            from_feedback=True,
                            fields=proposal,
                        )
                    elif pending:
                        # Keep a user or Codex draft intact but require a fresh look at new evidence.
                        pending["id"] = str(uuid4())
                return record
            elif action in ("revise", "restore"):
                if restore is not None and action == "restore":
                    prior = next((x for x in c["history"] if x["edition"] == restore), None)
                    if not prior:
                        raise ValueError("找不到指定历史版本")
                    pending = dict(fields=wording(prior), origin=f"恢复第 {restore} 版")
                elif action == "revise":
                    pending = dict(fields=wording(fields or c), origin=origin)
                else:
                    raise ValueError("请选择历史版本")
                if c["pending"] and c["pending"]["id"] != proposal_id:
                    raise ValueError("已有待确认的修订，请先核对")
                c["pending"] = dict(id=str(uuid4()), **pending)
            elif action in ("accept", "discard"):
                if not c["pending"] or c["pending"]["id"] != proposal_id:
                    raise ValueError("修订建议已变化，请重新打开")
                if action == "accept":
                    new = wording(fields or c["pending"]["fields"])
                    if new == wording(c):
                        raise ValueError("请先修改检查内容，或放弃本次修订")
                    c["history"].append(
                        dict(
                            **wording(c),
                            edition=current,
                            feedback=c["feedback"],
                            targets=c["targets"],
                            confirmed_at=c.get("confirmed_at"),
                            origin=c.get("revision_origin", c["origin"]),
                        )
                    )
                    for f in c["feedback"]:
                        c["learned"].append(dict(paper=f["paper"], family=f.get("family")))
                    c.update(
                        new,
                        edition=current + 1,
                        confirmed_at=now(),
                        revision_origin=c["pending"]["origin"],
                        confirmed_by="本人",
                        feedback=[],
                        targets=[],
                    )
                c["pending"] = None
            else:
                raise ValueError("未知经验操作")
            return dict(
                status=item["status"], targets=c["targets"], reviewer="本人", edition=c["edition"]
            )

        return self.repository.update_lesson(candidate_id, action, update)
