"""The prompt track now produces scoped review instructions."""

from scholar_rsi.evolution.runtime.contracts import EvolutionRunContext
from scholar_rsi.services.rsi_rule_library import CHECKS
from scholar_rsi.services.rsi_independent_evaluator import validate_sources


class P9PromptEvolutionAdapter:
    adapter_id = "scholar.p9.prompt"
    version = "2.0.0"
    execution_mode = "COMPOSITE"
    idempotent_execution = True

    def __init__(self, system_rsi_service):
        self.system_rsi = system_rsi_service

    def supports(self, target_id, track_id):
        return target_id == "scholar.critic" and track_id == "prompt"

    def validate_input(self, payload):
        validate_sources(payload["sources"])

    def execute(self, context: EvolutionRunContext, emit):
        sources = context.input["sources"]
        emit("OBSERVE", {"count": len(sources)})
        category = context.input.get("category")
        if category:
            rule, exception = CHECKS.get(
                category,
                (
                    f"逐项检查与「{category}」相关的主张、证据和修改位置。",
                    "不涉及本主题的段落",
                ),
            )
            proposal = dict(
                rule=rule,
                scope=category,
                exception=exception,
                test="在未参与归纳的新稿中复核，记录命中、误报和遗漏。",
            )
            origin = "本地检查建议"
        else:
            proposal = context.input["proposal"]
            origin = "Codex · 跨论文经验总结"
        item = self.system_rsi.register_candidate(
            context.project_id,
            sources,
            proposal,
            origin=origin,
            topic=category,
            run_id=context.run_id,
        )
        emit("QUALITY_GATE", {"decision": "需要本人确认"})
        return {"candidate": item["id"], "origin": origin}
