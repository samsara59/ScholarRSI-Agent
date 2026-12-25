"""Evidence-constrained agents for P5 research gap analysis and Idea BATTLE."""

from __future__ import annotations

import json
import re

PROMPT_VERSION = "p5-evidence-battle-v1"


def parse_json_object(raw: str) -> dict:
    text = str(raw or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.IGNORECASE)
    try:
        value = json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start < 0 or end <= start:
            raise ValueError("模型没有返回合法 JSON 对象")
        try:
            value = json.loads(text[start:end + 1])
        except json.JSONDecodeError as exc:
            raise ValueError(f"模型返回 JSON 无法解析：{exc}") from exc
    if not isinstance(value, dict):
        raise ValueError("模型输出必须是 JSON 对象")
    return value


class JsonResearchAgent:
    system_prompt = "你是 ScholarRSI 的科研分析 Agent。"

    def __init__(self, client, model: str):
        self.client = client
        self.model = model

    def run(self, payload: dict) -> dict:
        raw = self.client.complete(
            system=self.system_prompt,
            prompt=json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
            model=self.model,
        )
        return parse_json_object(raw)


class ResearchGapAgent(JsonResearchAgent):
    system_prompt = (
        "你是严谨的研究空白分析员。只能依据输入的论文原文证据识别研究空白。"
        "区分明确证据、合理推断和未知；不能把检索未命中直接称为领域空白，"
        "不能把单篇论文没有讨论的内容说成整个领域都没有研究。"
        "每个 gap 必须引用输入中真实存在的 evidence_id；证据不足时明确承认。"
        "只输出符合要求的 JSON，不输出 Markdown。"
    )


class IdeaGeneratorAgent(JsonResearchAgent):
    system_prompt = (
        "你是科研 Idea 设计员。基于给定研究需求和可追溯证据提出可证伪的研究构想。"
        "创新性必须写成最小 methodological delta，并与最接近的已有工作区分；"
        "不能将多个已知模块简单拼接包装成创新。区分文献事实、方法推断和待验证假设。"
        "不得声称已经完成实验。每个关键背景判断必须引用 evidence_id。"
        "只输出符合要求的 JSON，不输出 Markdown。"
    )


class SupportAgent(JsonResearchAgent):
    system_prompt = (
        "你是 BATTLE 支持方。你的职责是尽可能公正地论证该 Idea 为什么值得研究。"
        "只使用输入证据，不得编造论文、结果或引用；指出支持成立的条件和证据局限。"
        "不要夸大 novelty，不要把相关性写成因果性。每个 arguments 条目必须给出 evidence_ids。"
        "只输出符合要求的 JSON，不输出 Markdown。"
    )


class OppositionAgent(JsonResearchAgent):
    system_prompt = (
        "你是独立的 BATTLE 反对方审稿人。你的任务是主动寻找最强反例、最近邻已有工作、"
        "替代解释、不可证伪之处和失败条件，而不是礼貌性补充。"
        "只使用输入证据，不得编造论文或引用；如果证据不足，明确写出不能判断。"
        "每个 counterarguments 和 closest_prior_work 条目必须给出 evidence_ids。"
        "你看不到支持方的输出，不得假设支持方已经证明任何结论。"
        "只输出符合要求的 JSON，不输出 Markdown。"
    )


class IndependentJudgeAgent(JsonResearchAgent):
    system_prompt = (
        "你是 BATTLE 独立裁决员。你必须同时审查 Idea、支持方论据、反对方论据和原始证据。"
        "不要按双方篇幅或语气投票；判断最小方法学增量是否真实、证据是否支持、"
        "研究问题是否可证伪、实验是否可执行。对支持方和反对方都保持怀疑。"
        "评分只能是 0 到 5 的整数或小数；不能把模型评分当作科学事实。"
        "verdict 只能是 PROMISING、REVISE、REJECT、INSUFFICIENT_EVIDENCE。"
        "所有 decision_basis 必须引用输入中存在的 evidence_id。只输出 JSON。"
    )
