"""Single-paper learning. Do not turn copies or local observations into support votes."""

from collections import defaultdict
import re

from scholar_rsi.services.system_rsi_service import wording

GUIDE = """
只做单篇复盘。依据为编号意见和可定位的前后稿片段。相同沿用组仅代表同一次意见的传递。
正文和图注是定位线索，页级批注不能用来还原原句。区分导师意见、稿件事实和你的推断。
识别无效修订，例如只改图的颜色却未检验比较条件。遇到相反写作建议，解释分别适用的条件。
给出下一稿可操作的检查项。不得把排版偏好、情绪、删掉不利结果或模糊指令当成通用规则。
只返回 JSON 对象 {"text":"概述与证据边界","checks":[{"rule":"一个动作","scope":"触发条件",
"basis":"观察到的变动或未解问题","exception":"例外","test":"怎样验证","refs":[1,2]}]}。
refs 只用输入中存在的意见序号，最多 12 项，没有足够依据时 checks 为空。禁止虚构统计结果。
"""


def threads(rows):
    """Suggest a link only when time, author, study and text agree. Never delete a row."""
    buckets = defaultdict(list)
    for r in rows:
        if r["source_type"] != "PDF" or not r.get("source_time") or not r["reviewer"]:
            continue
        value = re.sub(r"^v\d+[.、-]?", "", re.sub(r"\s+", "", r["comment"]).casefold())
        if len(value) < 4:
            continue
        key = (r["manuscript_id"], r["reviewer"], r["source_time"])
        buckets[key].append((r["manuscript_version_no"], value, r["id"]))
    links = {}
    for batch in buckets.values():
        previous = []
        for version, value, key in sorted(batch):
            root = next(
                (
                    old
                    for v, text, old in previous
                    if v < version
                    and (
                        text == value
                        or (
                            len(text) >= 8
                            and value.startswith(text)
                            and value[len(text) :].startswith(("->", "→", "，", "。"))
                        )
                    )
                ),
                key,
            )
            links[key] = root
            previous.append((version, value, root))
    return links


def figure_warnings(text):
    """Find contradictory plot words in a numbered caption and its narrative mention."""
    text = " ".join(text.split())
    pattern = r"(?:\bFig(?:ure)?\.?\s*|图\s*)(\d{1,3})(?![\d.a-zA-Z]|[（(])"
    caption = r"(?:\bFig(?:ure)?\.?\s*|图\s*)(\d{1,3})(?:[.：:。]\s+)(.{8,420}?)(?=(?:\bFig(?:ure)?\.?\s*\d|图\s*\d|$)|(?<=[.。])\s+[A-Z0-9])"
    bar = r"\b(?:bar chart|bar plot|bars)\b|柱状图|条形图"
    curve = r"\b(?:curves?|line plot|line chart)\b|折线图|曲线图"

    def kind(value):
        a, b = bool(re.search(bar, value, re.I)), bool(re.search(curve, value, re.I))
        if a != b:
            return "柱状图" if a else "曲线图"

    caps = defaultdict(list)
    # Many captions describe the plot type only in their second sentence.
    for m in re.finditer(caption, text, re.I):
        end = re.search(
            r"(?:\bFig(?:ure)?\.?\s*\d|图\s*\d|\b(?:TABLE|Table)\s+[A-Z\d])",
            text[m.end() : m.end() + 240],
        )
        extra = text[m.end() : m.end() + (end.start() if end else 240)]
        more = (
            re.split(r"(?<=[.。])\s", extra.strip())[0]
            if re.match(r"^\s*(?:The |In |图|该|其中)", extra)
            else ""
        )
        caps[m[1]].append((m[2] + " " + more).strip())
    flags = {}
    for m in re.finditer(
        pattern + r"\s*(?:illustrates?|shows?|displays?|presents?|为|显示|给出|展示|中)([^.。]{2,135})",
        text,
        re.I,
    ):
        if len(caps[m[1]]) != 1:
            continue
        ref = caps[m[1]][0]
        a, b = kind(ref), kind(m[0])
        if a and b and a != b and not re.search(r"\([a-z]\)|（[a-z]）", ref, re.I):
            flags[m[1]] = dict(
                figure=m[1],
                message=f"图 {m[1]} 的图注描述{a}，正文描述{b}，请核对原图。",
                caption=ref,
                mention=m[0],
            )
    return list(flags.values())


def manuscript_warnings(text):
    """Also look for the same closed endpoint twice in a numbered piecewise formula."""
    flags = figure_warnings(text)
    lines = [line.strip().replace(r"\leq", "≤").replace("<=", "≤") for line in text.splitlines()]
    for i, line in enumerate(lines):
        if not re.fullmatch(r"\(\d{1,3}\)", line):
            continue
        before = lines[max(0, i - 16) : i]
        block = next(
            (
                j
                for j in range(len(before) - 1, -1, -1)
                if "\uf8f1" in before[j] or r"\begin{cases}" in before[j] or before[j].endswith("{")
            ),
            None,
        )
        if block is None:
            continue
        upper = {}
        for part in before[block + 1 :]:
            value = part.split("&")[-1].strip().rstrip("\\").strip()
            match = re.fullmatch(r"([a-zA-Z])\s*≤\s*(-?\d+(?:\.\d+)?)", value)
            if match:
                upper[match[1], match[2]] = value
        for part in before[block + 1 :]:
            value = part.split("&")[-1].strip().rstrip("\\").strip()
            match = re.fullmatch(r"(-?\d+(?:\.\d+)?)\s*≤\s*([a-zA-Z])\s*[≤<]\s*-?\d+(?:\.\d+)?", value)
            if match and (match[2], match[1]) in upper:
                flags.append(
                    dict(
                        equation=line,
                        message=f"式 {line} 的两个分支都包含 {match[2]} = {match[1]}，请核对边界取值。",
                        caption=upper[match[2], match[1]],
                        mention=value,
                    )
                )
    return flags


def checked_cards(cards, count):
    if not isinstance(cards, list) or len(cards) > 12:
        raise ValueError("单篇复盘最多保存 12 条检查建议")
    clean = []
    for item in cards:
        if not isinstance(item, dict):
            raise ValueError("检查建议格式无效")
        refs = item.get("refs")
        if (
            not isinstance(refs, list)
            or not refs
            or any(type(i) is not int or not 1 <= i <= count for i in refs)
        ):
            raise ValueError("建议必须指向选中的真实批注编号")
        basis = item.get("basis")
        if not isinstance(basis, str) or not basis.strip() or len(basis) > 2000:
            raise ValueError("请提供修改依据及不确定之处")
        clean.append(dict(**wording(item), basis=basis.strip(), refs=sorted(set(refs))))
    return clean


def compact(report):
    """Reuse the same review numbers in previews, saved notes and source links."""
    rows = report["observations"]
    indices = {r["id"]: i for i, r in enumerate(rows, 1)}
    items = []
    for i, row in enumerate(rows, 1):
        item = dict(
            no=i, version=row["version"], page=row["page"], comment=row["comment"], anchor=row["anchor"]
        )
        if row.get("anchor_mode") == "FIGURE_CAPTION":
            item["type"] = "图注"
        if row.get("thread") in indices:
            item["thread"] = indices[row["thread"]]
        if row["before"]:
            item["before"] = row["before"][:660]
        if row["after"]:
            item.update(
                after=row["after"][:660],
                comparison=row["comparison"],
                compared=row["comparison_version"],
            )
        if row["reply"]:
            item.update(reply=row["reply"]["text"][:300], stale=row["stale"])
        items.append(item)
    return dict(version=report["version"], observations=items, warnings=report["warnings"])


FORMULA_FIELDS = ("question", "formula", "legend", "baseline")
PATH_FIELDS = ("symbol", "gap", "change", "proof", "experiment", "evidence")


def formula_map(data):
    """Allow an incomplete plan, but expose missing links instead of certifying a claim."""
    if (
        not isinstance(data, dict)
        or not isinstance(data.get("parts"), list)
        or not 1 <= len(data["parts"]) <= 24
    ):
        raise ValueError("请填写主公式及至少一处改动，每份提纲最多 24 处")

    def fields(row, names):
        if not isinstance(row, dict) or any(
            not isinstance(row.get(k, ""), str) or len(row.get(k, "")) > 4000 for k in names
        ):
            raise ValueError("提纲的每个字段最多 4000 字")
        return {k: row.get(k, "").strip() for k in names}

    plan = fields(data, FORMULA_FIELDS)
    plan["parts"] = [fields(p, PATH_FIELDS) for p in data["parts"]]
    if not plan["question"] or not plan["formula"] or not all(p["symbol"] for p in plan["parts"]):
        raise ValueError("请至少填写研究问题、主公式和每个改动的位置")
    return plan
