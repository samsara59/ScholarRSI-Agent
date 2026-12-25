"""Orchestration for the independent three-role P5 BATTLE workflow."""

from scholar_rsi.agents.idea.battle_agents import (
    PROMPT_VERSION, SupportAgent, OppositionAgent, IndependentJudgeAgent,
)


class IdeaBattleWorkflow:
    """Run support, opposition and judge in isolated, ordered model calls.

    The support and opposition agents receive the same evidence packet but do
    not receive each other's output. The judge receives both structured
    assessments plus the original packet. The judge may use a distinct model.
    """

    def __init__(self, chat_client):
        self.chat_client = chat_client

    def execute(self, *, idea: dict, evidence_packet: dict,
                support_model: str, opposition_model: str,
                judge_model: str) -> dict:
        common = {
            "idea": idea,
            "evidence": evidence_packet.get("evidence", []),
            "rules": [
                "仅允许使用输入 evidence_id；不得创造引用编号。",
                "文献事实、逻辑推断、待验证假设必须分开。",
                "如果原文没有支持某项陈述，明确标记为未证实。",
                "不要提供隐藏思维链；只提供简洁、可审查的论据和结论依据。",
            ],
        }
        support = SupportAgent(self.chat_client, support_model).run({
            "task": "battle_support",
            **common,
            "output_schema": {
                "position": "支持/有条件支持/无法支持",
                "arguments": [{"claim": "支持论点", "evidence_ids": ["S1"], "reasoning": "简要依据"}],
                "strengths": ["优势"],
                "limitations": ["证据局限"],
                "overall_confidence": 0.0,
            },
        })
        opposition = OppositionAgent(self.chat_client, opposition_model).run({
            "task": "battle_opposition",
            **common,
            "output_schema": {
                "position": "反对/有条件反对/证据不足",
                "counterarguments": [{"claim": "反对论点", "evidence_ids": ["S2"], "reasoning": "简要依据", "severity": "HIGH|MEDIUM|LOW"}],
                "closest_prior_work": [{"work": "已有工作描述", "evidence_ids": ["S2"], "similarity": "相似处", "difference": "差异"}],
                "alternative_explanations": ["替代解释"],
                "failure_conditions": ["可能失败的条件"],
                "unresolved_questions": ["仍无法判断的问题"],
                "overall_confidence": 0.0,
            },
        })
        judge = IndependentJudgeAgent(self.chat_client, judge_model).run({
            "task": "battle_independent_judgment",
            **common,
            "support_assessment": support,
            "opposition_assessment": opposition,
            "output_schema": {
                "verdict": "PROMISING|REVISE|REJECT|INSUFFICIENT_EVIDENCE",
                "scores": {
                    "novelty": 0,
                    "evidence_strength": 0,
                    "falsifiability": 0,
                    "methodological_delta": 0,
                    "feasibility": 0,
                    "significance": 0,
                },
                "summary": "裁决摘要",
                "critical_issues": ["关键问题"],
                "revision_requirements": ["必须修改的内容"],
                "decision_basis": [{"claim": "判断依据", "evidence_ids": ["S1", "S2"]}],
                "unresolved_questions": ["待解决问题"],
            },
        })
        return {
            "prompt_version": PROMPT_VERSION,
            "support": support,
            "opposition": opposition,
            "judge": judge,
        }
