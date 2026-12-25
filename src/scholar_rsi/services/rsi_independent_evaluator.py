"""Reject duplicate research evidence before submitting a task or confirming a rule."""

import re
import unicodedata

from scholar_rsi.adapters.codex import fingerprint


def clean(value):
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", value).casefold())


def family(paper):
    profile = paper.get("profile", {})
    raw = profile.get("paper_family_id") or profile.get("family") or paper.get("doi") or paper["title"]
    key = clean(
        re.sub(r"(?i)(?:[-_ ]*v(?:er)?\.?\s*\d+|初稿|终稿|修订稿|修改稿|返修稿)$", "", raw.strip())
    )
    if not key:
        raise ValueError("请先填写可识别的研究名称")
    return fingerprint(key)


def validate_sources(sources):
    if len(sources) < 2 or len({s["family"] for s in sources}) < 2:
        raise ValueError("至少选择两项独立研究，同一论文的多个版本只计一次")
    if len({s["kind"] for s in sources}) != 1:
        raise ValueError("个人修订与外部范文请分开总结")
    if len({s["family"] for s in sources}) != len(sources):
        raise ValueError("包含同一研究的多个版本或关联章节，请每项研究只保留一个来源")
    texts = [clean(s["text"]) for s in sources]
    if not all(texts) or len(set(texts)) != len(texts):
        raise ValueError("材料重复或为空，无法验证独立性")
