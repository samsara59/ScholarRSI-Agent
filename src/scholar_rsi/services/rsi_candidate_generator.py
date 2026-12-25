"""Local review observations. Imported labels are hypotheses until a user accepts them."""

import json
import re
from functools import lru_cache
from collections import defaultdict

from .rsi_independent_evaluator import family
from .rsi_rule_library import CHECKS

PATTERNS = {
    "证据不足": r"引用|参考文献|论据|论点|论证不足|没有论证|证据|支持|依据|citation|reference",
    "贡献不清": r"新颖|贡献|创新|动机|novelty|contribution|motivation|突出特点",
    "论证结构": r"逻辑|论证结构|段落|衔接|过渡|顺序|论证|因果|和前面.{0,12}关系|不对应|循环解释|跑题|中心句|先后关系|铺垫|没[有]?关系|联系[弱上]|之间的关系",
    "表述与篇幅": r"句子太长|句子结构|长句|语法|被动语态|主语|篇幅|挤挤水分|缩短|比较级|最高级|简写|太长|分段",
    "泛化边界": r"泛化|外部验证|留出|验证集|数据划分|数据泄漏|generaliz",
    "实验对照": r"对比|对照|消融|基线|baseline|ablation|实验方式|指标|实验设置|实验结果|evaluation(?! scheme)|sota method",
    "图表说明": r"图[表示例注号\d ]|表[格注号\d ]|坐标|图中|这[张幅个]图|\b(?:figure|table|fig)\b",
    "术语不一": r"术语|缩写|统一|保持一致|定义|符号|大小写|abbreviation|名字|概念|命名",
    "方法细节": r"具体|细节|说明|解释|为什么|如何|怎么|复现|公式|定理|property|implementation|feedback|投影",
}
IMPORTS = {"PDF", "DOCX", "HUMAN"}


def clean_comment(value):
    # FreeText boxes wrap even within Chinese words. Do not remove English word boundaries.
    return re.sub(r"(?<=[一-鿿])\s+(?=[一-鿿])", "", " ".join(value.split()))


def classify(row):
    if row["status"] not in ("CONFIRMED", "RESOLVED") or row["source_type"] not in IMPORTS:
        return "", False
    if row["override"] is not None:
        return json.loads(row["override"]), True
    if row["category"] in CHECKS:
        return row["category"], row["source_type"] == "HUMAN"
    if row["source_type"] == "HUMAN":
        return "", True  # Respects the manual "do not include" choice.
    text = clean_comment(row["comment"])
    if row["category"] == "FIGURE" and not re.search("实验方式|指标|实验设计", text):
        return "图表说明", False
    return next(
        (topic for topic, pattern in PATTERNS.items() if re.search(pattern, text, re.I)),
        "待归类",
    ), False


def reviews(conn):
    rows = conn.execute("""
        SELECT a.id,a.manuscript_id,a.comment,a.quote,a.section_key,a.manuscript_version_no,
               a.category,a.source_type,a.source_name,a.source_locator,a.status,m.current_version_no,
               r.value_json AS reply_json,t.value_json AS override,
               json_extract(a.provenance_json,'$.p3_source_id') AS document_id,
               json_extract(a.provenance_json,'$.page_number') AS page,
               json_extract(a.provenance_json,'$.anchor_mode') AS anchor_mode,
               COALESCE(json_extract(a.provenance_json,'$.source_date'),
                        json_extract(a.provenance_json,'$.source_created_at')) AS source_time,
               COALESCE(json_extract(a.provenance_json,'$.raw_annotation.annotation_type'),
                        json_extract(a.provenance_json,'$.annotation_subtype')) AS subtype,
               COALESCE(json_extract(a.provenance_json,'$.reviewer'),json_extract(a.provenance_json,'$.author')) AS reviewer,
               json_extract(a.provenance_json,'$.round') AS round
        FROM mentor_annotations a JOIN manuscripts m ON m.id=a.manuscript_id
        LEFT JOIN app_settings r ON r.key='reply.' || a.id
        LEFT JOIN app_settings t ON t.key='lesson.topic.' || a.id
        WHERE a.project_id=m.project_id AND a.status!='REJECTED' AND m.archived_at IS NULL
        ORDER BY a.created_at DESC,a.id DESC""")
    for raw in rows:
        row = dict(raw)
        # Legacy FreeText rectangles often contain the note itself plus fragments of the
        # text underneath. Never export that box as a document quotation.
        if row["source_type"] == "PDF" and row["anchor_mode"] not in ("TEXT_GEOMETRY", "FIGURE_CAPTION"):
            if row["subtype"] in ("FreeText", "Text") or (
                row["quote"] and row["comment"].strip() == row["quote"].strip()
            ):
                row["quote"] = ""
                row["anchor_mode"] = "PAGE_ONLY"
        row["topic"], row["accepted"] = classify(row)
        row.pop("override")
        reply = row["reply"] = json.loads(row.pop("reply_json") or "null")
        row["stale"] = bool(reply and reply["version"] != row["current_version_no"])
        yield row


def catalog(conn):
    return {
        r["id"]: dict(r, profile=json.loads(r["profile_json"]))
        for r in conn.execute(
            "SELECT id,title,project_id,profile_json,current_version_no FROM manuscripts WHERE archived_at IS NULL"
        )
    }


def memberships(book, inbox):
    return book["profile"].get("groups", [book["project_id"]]) or [inbox]


def research_key(books, mid, section=""):
    doc = books[mid]
    mapped = doc["profile"].get("mapping", {}).get(section)
    return family(books.get(mapped, doc))


def observations(rows, books):
    grouped = defaultdict(list)
    for row in rows:
        if not row["topic"]:
            continue
        mid = row["manuscript_id"]
        try:
            key = research_key(books, mid, row["section_key"])
        except ValueError:
            key = ""
        grouped[row["topic"]].append((row, key))
    return sorted(
        [
            dict(
                topic=topic,
                ids=[r["id"] for r, _ in items],
                families=len({k for _, k in items if k}),
                accepted=len({k for r, k in items if k and r["accepted"]}),
                pending=sum(not r["accepted"] for r, _ in items),
            )
            for topic, items in grouped.items()
        ],
        key=lambda g: -len(g["ids"]),
    )


def source(row, books):
    mid = row["manuscript_id"]
    return dict(
        kind="revision",
        paper=mid,
        id=row["id"],
        title=books[mid]["title"],
        family=research_key(books, mid, row["section_key"]),
        key=row["section_key"],
        version=row["manuscript_version_no"],
        locator=row["source_locator"] or row["section_key"],
        text=(row["quote"] + "\n" + row["comment"]).strip(),
        annotation=True,
    )


def collect(db, project_id, inbox):
    with db.read() as conn:
        books = catalog(conn)
        groups = {}
        for row in reviews(conn):
            doc = books[row["manuscript_id"]]
            if not (row["topic"] and row["accepted"] and project_id in memberships(doc, inbox)):
                continue
            try:
                evidence = source(row, books)
            except ValueError:
                continue
            groups.setdefault(row["topic"], {}).setdefault(evidence["family"], evidence)
        return groups


# Typographic ligatures are common in PDF copies. Keep all offsets in original characters.
_LIGATURES = str.maketrans(
    {"ﬀ": "ff", "ﬁ": "fi", "ﬂ": "fl", "ﬃ": "ffi", "ﬄ": "ffl", "ﬅ": "st", "ﬆ": "st"}
)


@lru_cache(maxsize=24)
def _unfold(text):
    flat = text.translate(_LIGATURES)
    expansions = []
    delta = 0
    if len(flat) != len(text):
        for match in re.finditer("[ﬀ-ﬆ]", text):
            start = match.start() + delta
            n = len(match.group().translate(_LIGATURES))
            expansions.append((start, start + n))
            delta += n - 1
    return flat, expansions


def excerpt(text, quote):
    """Only return a unique literal or whitespace-normalized match, never a guessed paragraph."""
    if not quote.strip():
        return None
    words = quote.translate(_LIGATURES).split()
    if len(words) > 600 or len(quote) > 5000:
        return None
    pattern = re.compile(r"\s+".join(re.escape(w) for w in words), re.I)
    text, expansions = _unfold(text)
    match = pattern.search(text)
    if not match or pattern.search(text, match.start() + 1):
        return None
    span = match.span()
    if any(a < pos < b for pos in span for a, b in expansions):
        return None
    return tuple(pos - sum(b - a - 1 for a, b in expansions if b <= pos) for pos in span)


def context(text, start, end):
    return text[max(0, start - 100) : min(start + 1100, end + 100)]


def trace(conn, row, books, snapshots=None):
    """Compare the anchored original with the next version that changed this section."""
    item = source(row, books)
    item.update(
        comment=row["comment"],
        quote=row["quote"],
        page=row["page"],
        reviewer=row["reviewer"],
        round=row["round"],
        source_type=row["source_type"],
        anchor_mode=row.get("anchor_mode"),
        topic=row["topic"],
        topic_confirmed=row["accepted"],
        thread=row.get("thread"),
        reply=row["reply"],
        stale=row["stale"],
        before="",
        after="",
        anchor="未能唯一定位原文",
        comparison="没有后续章节修订",
    )
    version = item["version"]

    if snapshots is None:
        snapshots = {}
    key = (item["paper"], item["key"])
    if key not in snapshots:
        snapshots[key] = []
        for v in conn.execute(
            """SELECT version_no,snapshot_json FROM manuscript_versions
            WHERE manuscript_id=? ORDER BY version_no""",
            (item["paper"],),
        ):
            section = next(
                (
                    s
                    for s in json.loads(v["snapshot_json"])["sections"]
                    if s["section_key"] == item["key"]
                ),
                None,
            )
            if section:
                snapshots[key].append((v["version_no"], section["content"]))
    versions = ((num, body) for num, body in snapshots[key] if num >= version)
    first, old = next(versions, (None, ""))
    if first != version:
        item["anchor"] = "未找到所标注的稿件版本"
        return item
    saved = conn.execute(
        "SELECT value_json FROM app_settings WHERE key=?", ("lesson.anchor." + row["id"],)
    ).fetchone()
    manual = json.loads(saved[0]) if saved else ""
    quote = manual or row["quote"]
    span = excerpt(old, quote)
    if manual:
        item["aligned_quote"] = manual
    if span:
        start, end = span
        item.update(before=context(old, start, end), anchor="手动定位" if manual else "已定位")
    elif row.get("anchor_mode") == "PAGE_ONLY":
        item["anchor"] = "仅定位到批注页" if row.get("page") else "仅有批注位置"
    elif not row["quote"] and len(old) <= 1100:
        item.update(before=old, anchor="整节意见，未指定引文")
    # Record exact persistence separately from a later edit. Never label an unmatched
    # passage as deleted, or an edit elsewhere in a whole-paper snapshot as a fix.
    for number, new in versions:
        if new == old:
            continue
        if "next_version" not in item:
            item.update(next_version=number, comparison="所在章节有改动，未能对齐这段原文")
        if row.get("anchor_mode") == "PAGE_ONLY" and not manual:
            break
        if len(old) <= 1100 and len(new) <= 1100:
            item.update(after=new, comparison="整节对照", comparison_version=number)
        elif span:
            same = excerpt(new, quote)
            if same:
                item.update(after=context(new, *same), comparison_version=number)
                item.update(last_seen=number, comparison=f"至 v{number} 仍能找到这段引文")
                continue
            else:
                left, right = old[max(0, start - 40) : start], old[end : end + 40]
                if len(left) >= 16 and len(right) >= 16 and new.count(left) == new.count(right) == 1:
                    a, b = new.index(left) + len(left), new.index(right)
                    if a <= b <= a + 1000:
                        item.update(
                            after=context(new, a, b),
                            comparison_version=number,
                            comparison=f"v{number} 前后文对齐，请人工复核",
                        )
                        break
                if item.get("last_seen"):
                    item["comparison"] = f"至 v{item['last_seen']} 仍有原句，此后无法对齐"
                continue
        break
    return item
