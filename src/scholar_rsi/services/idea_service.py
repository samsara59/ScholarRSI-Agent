"""P5 service for evidence-grounded research gaps, Idea generation and BATTLE."""

from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Any

from scholar_rsi.agents.idea.battle_agents import (
    PROMPT_VERSION, ResearchGapAgent, IdeaGeneratorAgent,
)
from scholar_rsi.storage.idea_repository import IdeaRepository
from scholar_rsi.workflows.idea_battle import IdeaBattleWorkflow


WEIGHTS = {
    "novelty": 0.22,
    "evidence_strength": 0.20,
    "falsifiability": 0.15,
    "methodological_delta": 0.18,
    "feasibility": 0.15,
    "significance": 0.10,
}

EVIDENCE_ARRAY_KEYS = {
    "evidence_ids", "supporting_evidence_ids", "counter_evidence_ids",
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _text(value: Any, limit: int = 12000) -> str:
    return str(value or "").strip()[:limit]


def _string_list(value: Any, *, max_items: int = 30) -> list[str]:
    if not isinstance(value, list):
        return []
    result = []
    for item in value[:max_items]:
        text = _text(item, 2000)
        if text:
            result.append(text)
    return result


def _clamp_score(value: Any) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.0
    if not math.isfinite(number):
        return 0.0
    return round(max(0.0, min(5.0, number)), 2)


def _clamp_confidence(value: Any) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.0
    if not math.isfinite(number):
        return 0.0
    return round(max(0.0, min(1.0, number)), 3)


def _validate_evidence_refs(value: Any, allowed: set[str]) -> tuple[Any, list[str]]:
    """Remove invented evidence IDs while retaining an audit list."""
    invalid: list[str] = []

    def visit(node):
        if isinstance(node, dict):
            for key, child in list(node.items()):
                if key in EVIDENCE_ARRAY_KEYS and isinstance(child, list):
                    valid = []
                    for raw in child:
                        evidence_id = str(raw)
                        if evidence_id in allowed:
                            if evidence_id not in valid:
                                valid.append(evidence_id)
                        else:
                            invalid.append(evidence_id)
                    node[key] = valid
                else:
                    visit(child)
        elif isinstance(node, list):
            for child in node:
                visit(child)

    visit(value)
    return value, sorted(set(invalid))


def _count_uncited_claims(payload: dict, field_names: tuple[str, ...]) -> int:
    count = 0
    for field in field_names:
        items = payload.get(field, [])
        if not isinstance(items, list):
            continue
        for item in items:
            if isinstance(item, dict) and _text(item.get("claim")) and not item.get("evidence_ids"):
                count += 1
    return count


class IdeaService:
    """Application service; delegates retrieval to P4 and SQL to IdeaRepository."""

    def __init__(self, database, rag_service):
        self.database = database
        self.rag = rag_service
        self.repository = IdeaRepository(database)

    def migrate_legacy_artifacts(self) -> int:
        return self.repository.migrate_legacy_artifacts()

    @staticmethod
    def _chat_client(provider: str, base_url: str | None, api_key: str | None):
        from scholar_rsi.services.rag_service import RAGService
        return RAGService._make_chat_client(provider, base_url, api_key)

    def create_draft(self, *, project_id: str, title: str, problem: str,
                     hypothesis: str = "", contribution: str = "", scope: str = "",
                     novelty_claim: str = "", methodological_delta: str = "",
                     expected_contribution: str = "", risks: str = "") -> dict:
        """Create a manual draft. It is not represented as evidence-backed."""
        content = {
            "problem": _text(problem),
            "research_question": _text(problem),
            "hypothesis": _text(hypothesis),
            "contribution": _text(contribution),
            "novelty_claim": _text(novelty_claim),
            "minimal_methodological_delta": _text(methodological_delta),
            "expected_contribution": _text(expected_contribution),
            "scope": _text(scope),
            "risks": _string_list(risks.splitlines()) if isinstance(risks, str) else _string_list(risks),
            "evidence_status": "NO_EVIDENCE_ATTACHED",
        }
        return self.repository.create_idea(
            project_id=project_id, title=title, content=content,
            evidence_packet={"project_id": project_id, "evidence": []},
            generation_meta={"source": "MANUAL", "created_at": _now()},
            status="DRAFT", change_reason="人工创建初始草稿",
        )

    def update_version(self, idea_id: str, *, title: str, content: dict,
                       expected_version: int, change_reason: str,
                       evidence_packet: dict | None = None) -> dict:
        return self.repository.create_version(
            idea_id, title=title, content=content, expected_version=expected_version,
            change_reason=change_reason, evidence_packet=evidence_packet,
            generation_meta={"source": "MANUAL_REVISION", "created_at": _now()},
        )

    def _retrieve_packet(self, queries: list[str], *, project_id: str,
                         top_k: int, mode: str,
                         embedding_provider: str | None = None,
                         embedding_model: str = "",
                         embedding_base_url: str | None = None,
                         embedding_api_key: str | None = None,
                         embedding_client=None) -> tuple[dict, dict]:
        unique: dict[str, dict] = {}
        warnings: list[str] = []
        actual_modes: list[str] = []
        for query in queries:
            query = _text(query, 2000)
            if not query:
                continue
            result = self.rag.search(
                query, project_id=project_id, top_k=max(4, top_k), mode=mode,
                embedding_provider=embedding_provider,
                embedding_model=embedding_model,
                base_url=embedding_base_url, api_key=embedding_api_key,
                embedding_client=embedding_client,
            )
            actual_modes.append(result.get("actual_mode", mode))
            warnings.extend(result.get("warnings", []))
            for item in result.get("results", []):
                unique.setdefault(item["id"], dict(item))
        ordered = sorted(
            unique.values(),
            key=lambda item: (-float(item.get("retrieval_score", 0.0)),
                              item.get("source_title", ""), item.get("chunk_index", 0)),
        )[:max(2, min(int(top_k), 40))]
        evidence = []
        for index, item in enumerate(ordered, 1):
            evidence.append({
                "evidence_id": f"S{index}",
                "source_id": item["source_id"],
                "source_title": item.get("source_title", ""),
                "doi": item.get("source_doi", ""),
                "parse_run_id": item["parse_run_id"],
                "section_id": item["section_id"],
                "section": item.get("heading", ""),
                "page_start": item.get("page_start"),
                "page_end": item.get("page_end"),
                "chunk_id": item["id"],
                "quote": item.get("content", ""),
                "locator": item.get("locator", {}),
            })
        packet = {
            "project_id": project_id,
            "query": " | ".join(_text(q, 300) for q in queries if _text(q)),
            "evidence": evidence,
            "warnings": sorted(set(warnings)),
        }
        metadata = {
            "requested_mode": mode,
            "actual_modes": sorted(set(actual_modes)),
            "warnings": sorted(set(warnings)),
            "evidence_count": len(evidence),
            "distinct_sources": len({item["source_id"] for item in evidence}),
        }
        return packet, metadata

    @staticmethod
    def _require_multi_paper_evidence(packet: dict, purpose: str) -> None:
        evidence = packet.get("evidence", [])
        sources = {item.get("source_id") for item in evidence if item.get("source_id")}
        if len(sources) < 2:
            raise ValueError(
                f"{purpose} 至少需要当前项目中两篇已解析并完成 P4 索引的不同论文；"
                f"本次只检索到 {len(sources)} 篇。请先完成文献解析、P4 文本/向量建库，再重试。"
            )

    def discover_gaps(self, *, project_id: str, research_question: str,
                      llm_provider: str = "codex", llm_model: str = "codex",
                      llm_base_url: str | None = None, llm_api_key: str | None = None,
                      embedding_provider: str | None = None, embedding_model: str = "",
                      embedding_base_url: str | None = None, embedding_api_key: str | None = None,
                      embedding_client=None, chat_client=None, retrieval_mode: str = "hybrid",
                      top_k: int = 12, idempotency_key: str | None = None) -> dict:
        question = _text(research_question, 4000)
        if not question:
            raise ValueError("研究问题不能为空")
        if idempotency_key:
            for previous in self.repository.list_gaps(project_id, limit=500):
                execution_meta = (previous.get("result") or {}).get("execution_meta") or {}
                if execution_meta.get("idempotency_key") == idempotency_key:
                    previous["retrieval_metadata"] = {
                        "idempotent_replay": True,
                        "evidence_count": len((previous.get("evidence_packet") or {}).get("evidence", [])),
                        "distinct_sources": len({
                            item.get("source_id")
                            for item in (previous.get("evidence_packet") or {}).get("evidence", [])
                            if item.get("source_id")
                        }),
                    }
                    return previous
        packet, metadata = self._retrieve_packet(
            [question, question + " 研究局限 方法不足 future work limitation"],
            project_id=project_id, top_k=top_k, mode=retrieval_mode,
            embedding_provider=embedding_provider, embedding_model=embedding_model,
            embedding_base_url=embedding_base_url, embedding_api_key=embedding_api_key,
            embedding_client=embedding_client,
        )
        self._require_multi_paper_evidence(packet, "研究空白识别")
        client = chat_client or self._chat_client(llm_provider, llm_base_url, llm_api_key)
        output = ResearchGapAgent(client, llm_model).run({
            "task": "identify_research_gaps",
            "research_question": question,
            "evidence": packet["evidence"],
            "rules": [
                "检索未命中不能证明某方向不存在研究。",
                "每个 gap 至少引用一条真实证据，并区分事实与推断。",
                "说明检索覆盖范围与证据不足，不能宣称系统综述已穷尽全部文献。",
                "识别冲突、限制、方法缺口、数据缺口、评估缺口时要给出证据依据。",
            ],
            "output_schema": {
                "summary": "当前证据范围内的简短概述",
                "gaps": [{
                    "title": "研究空白标题",
                    "gap_type": "CONTRADICTION|LIMITATION|METHOD_GAP|DATA_GAP|EVALUATION_GAP|UNDEREXPLORED",
                    "description": "具体缺口及其边界",
                    "supporting_evidence_ids": ["S1"],
                    "counter_evidence_ids": ["S2"],
                    "why_it_matters": "科学意义",
                    "falsifiable_question": "可检验研究问题",
                    "confidence": 0.0,
                    "limitations": ["证据覆盖局限"],
                }],
                "coverage_limitations": ["检索覆盖限制"],
                "unresolved_questions": ["尚不能判断的问题"],
            },
        })
        gaps = output.get("gaps", [])
        if not isinstance(gaps, list) or not gaps:
            raise ValueError("研究空白分析没有返回 gaps 数组；本次结果未保存")
        allowed = {item["evidence_id"] for item in packet["evidence"]}
        checked = []
        for item in gaps[:20]:
            if not isinstance(item, dict):
                continue
            clean, invalid = _validate_evidence_refs(dict(item), allowed)
            clean["title"] = _text(clean.get("title"), 500)
            clean["description"] = _text(clean.get("description"), 5000)
            clean["gap_type"] = _text(clean.get("gap_type"), 80).upper()
            if clean["gap_type"] not in {"CONTRADICTION", "LIMITATION", "METHOD_GAP", "DATA_GAP", "EVALUATION_GAP", "UNDEREXPLORED"}:
                clean["gap_type"] = "UNDEREXPLORED"
            clean["why_it_matters"] = _text(clean.get("why_it_matters"), 3000)
            clean["falsifiable_question"] = _text(clean.get("falsifiable_question"), 2000)
            clean["confidence"] = _clamp_confidence(clean.get("confidence", 0.0))
            clean["limitations"] = _string_list(clean.get("limitations"))
            clean["invalid_evidence_ids"] = invalid
            clean["evidence_status"] = "CITATIONS_VALID" if not invalid and (clean.get("supporting_evidence_ids") or clean.get("counter_evidence_ids")) else "REVIEW_REQUIRED"
            if clean["title"] and clean["description"]:
                checked.append(clean)
        if not checked:
            raise ValueError("模型未返回包含标题和描述的有效研究空白")
        result = {
            "summary": _text(output.get("summary"), 5000),
            "gaps": checked,
            "coverage_limitations": _string_list(output.get("coverage_limitations")),
            "unresolved_questions": _string_list(output.get("unresolved_questions")),
            "verified_fact": False,
            "status": "GAP_PENDING_HUMAN_REVIEW",
            "execution_meta": {
                "idempotency_key": str(idempotency_key) if idempotency_key else None,
                "stage": "M4_2_EVIDENCE_DISCOVERY",
            },
        }
        stored = self.repository.create_gap(
            project_id=project_id, query=question, retrieval_mode=retrieval_mode,
            llm_provider=llm_provider, llm_model=llm_model,
            result=result, evidence_packet=packet,
        )
        stored["retrieval_metadata"] = metadata
        return stored

    def decide_gap(self, gap_id: str, *, decision: str,
                   reviewer: str = "LOCAL_USER", reason: str = "") -> dict:
        return self.repository.decide_gap(
            gap_id, decision=decision, reviewer=reviewer, reason=reason
        )

    def list_gaps(self, project_id: str, *, limit: int = 100) -> list[dict]:
        return self.repository.list_gaps(project_id, limit=limit)

    def generate_ideas(self, *, project_id: str, research_brief: str,
                       gap_id: str | None = None, gap_index: int = 0,
                       count: int = 3, llm_provider: str = "codex",
                       llm_model: str = "codex", llm_base_url: str | None = None,
                       llm_api_key: str | None = None,
                       embedding_provider: str | None = None, embedding_model: str = "",
                       embedding_base_url: str | None = None, embedding_api_key: str | None = None,
                       embedding_client=None, chat_client=None,
                       retrieval_mode: str = "hybrid", top_k: int = 12,
                       idempotency_key: str | None = None) -> list[dict]:
        brief = _text(research_brief, 6000)
        if not brief:
            raise ValueError("研究需求不能为空")
        if idempotency_key:
            replayed = []
            for existing in self.repository.list_ideas(project_id, limit=1000):
                full = self.repository.get_idea(existing["id"])
                meta = (full or {}).get("generation_meta") or {}
                if meta.get("idempotency_key") == idempotency_key:
                    replayed.append(full)
            if replayed:
                return replayed
        count = max(1, min(int(count), 5))
        selected_gap = None
        if gap_id:
            selected_gap = self.repository.get_gap(gap_id)
            if selected_gap is None or selected_gap["project_id"] != project_id:
                raise ValueError("研究空白不存在或不属于当前项目")
            if selected_gap["status"] != "ACCEPTED":
                raise ValueError("请先人工接受研究空白，再基于它生成 Idea")
            gaps = selected_gap["result"].get("gaps", [])
            if not 0 <= int(gap_index) < len(gaps):
                raise IndexError("gap_index 超出研究空白列表范围")
            gap_payload = gaps[int(gap_index)]
            packet = selected_gap["evidence_packet"]
            metadata = {"source": "ACCEPTED_RESEARCH_GAP", "gap_id": gap_id,
                        "evidence_count": len(packet.get("evidence", [])),
                        "distinct_sources": len({x.get("source_id") for x in packet.get("evidence", [])})}
        else:
            packet, metadata = self._retrieve_packet(
                [brief, brief + " closest prior work novelty limitation"],
                project_id=project_id, top_k=top_k, mode=retrieval_mode,
                embedding_provider=embedding_provider, embedding_model=embedding_model,
                embedding_base_url=embedding_base_url, embedding_api_key=embedding_api_key,
                embedding_client=embedding_client,
            )
            gap_payload = None
        self._require_multi_paper_evidence(packet, "Idea 生成")
        client = chat_client or self._chat_client(llm_provider, llm_base_url, llm_api_key)
        output = IdeaGeneratorAgent(client, llm_model).run({
            "task": "generate_research_ideas",
            "research_brief": brief,
            "accepted_research_gap": gap_payload,
            "evidence": packet["evidence"],
            "count": count,
            "design_rules": [
                "每个 Idea 必须包含可证伪研究问题和可执行实验方向。",
                "创新性必须写成最小方法学增量，并对比最接近已有工作。",
                "不要把模块组合、换数据集或增加损失项本身当作创新。",
                "不能声称实验已经完成；所有结果只能写成预期或待验证。",
                "关键文献判断必须引用输入 evidence_id。",
            ],
            "output_schema": {
                "ideas": [{
                    "title": "Idea 标题",
                    "problem": "科学问题",
                    "research_question": "研究问题",
                    "hypothesis": "可证伪假设",
                    "novelty_claim": "最小方法学增量与新颖性主张",
                    "closest_prior_work": [{"work": "最接近工作", "evidence_ids": ["S1"], "similarity": "相似处", "difference": "差异"}],
                    "minimal_methodological_delta": "与已有方法相比新增的最小机制",
                    "mechanism": "方法机制说明",
                    "expected_contribution": "预期贡献",
                    "falsifiable_predictions": ["可检验预测"],
                    "experimental_requirements": ["数据/基线/指标/消融"],
                    "feasibility": "可行性分析",
                    "risks": ["风险"],
                    "open_questions": ["未解决问题"],
                    "evidence_ids": ["S1", "S2"],
                }],
            },
        })
        raw_ideas = output.get("ideas", [])
        if not isinstance(raw_ideas, list) or not raw_ideas:
            raise ValueError("Idea 生成模型没有返回 ideas 数组")
        allowed = {item["evidence_id"] for item in packet["evidence"]}
        created = []
        for item in raw_ideas[:count]:
            if not isinstance(item, dict):
                continue
            clean, invalid = _validate_evidence_refs(dict(item), allowed)
            title = _text(clean.get("title"), 500)
            if not title:
                continue
            content = {
                "problem": _text(clean.get("problem"), 5000),
                "research_question": _text(clean.get("research_question"), 3000),
                "hypothesis": _text(clean.get("hypothesis"), 3000),
                "novelty_claim": _text(clean.get("novelty_claim"), 5000),
                "closest_prior_work": clean.get("closest_prior_work", []) if isinstance(clean.get("closest_prior_work"), list) else [],
                "minimal_methodological_delta": _text(clean.get("minimal_methodological_delta"), 5000),
                "mechanism": _text(clean.get("mechanism"), 5000),
                "expected_contribution": _text(clean.get("expected_contribution"), 3000),
                "falsifiable_predictions": _string_list(clean.get("falsifiable_predictions")),
                "experimental_requirements": _string_list(clean.get("experimental_requirements")),
                "feasibility": _text(clean.get("feasibility"), 3000),
                "risks": _string_list(clean.get("risks")),
                "open_questions": _string_list(clean.get("open_questions")),
                "evidence_ids": clean.get("evidence_ids", []),
                "invalid_evidence_ids": invalid,
                "evidence_status": "CITATIONS_VALID" if not invalid and clean.get("evidence_ids") else "REVIEW_REQUIRED",
                "research_brief": brief,
            }
            meta = {
                "source": "LLM_GENERATED",
                "llm_provider": llm_provider,
                "llm_model": llm_model,
                "prompt_version": PROMPT_VERSION,
                "gap_id": gap_id,
                "retrieval_metadata": metadata,
                "generated_at": _now(),
                "idempotency_key": str(idempotency_key) if idempotency_key else None,
            }
            created.append(self.repository.create_idea(
                project_id=project_id, title=title, content=content,
                evidence_packet=packet, generation_meta=meta,
                status="GENERATED_PENDING_HUMAN_REVIEW",
                origin_gap_id=gap_id,
                change_reason="由已检索文献证据生成的初始 Idea",
            ))
        if not created:
            raise ValueError("模型输出中没有可保存的有效 Idea")
        return created

    def run_battle(self, *, idea_id: str, project_id: str,
                   llm_provider: str = "codex", llm_model: str = "codex",
                   support_model: str | None = None, opposition_model: str | None = None,
                   judge_model: str | None = None,
                   llm_base_url: str | None = None, llm_api_key: str | None = None,
                   embedding_provider: str | None = None, embedding_model: str = "",
                   embedding_base_url: str | None = None, embedding_api_key: str | None = None,
                   embedding_client=None, chat_client=None,
                   retrieval_mode: str = "hybrid", top_k: int = 16,
                   idempotency_key: str | None = None) -> dict:
        idea = self.repository.get_idea(idea_id)
        if idea is None or idea["project_id"] != project_id:
            raise ValueError("Idea 不存在或不属于当前项目")
        pending_battle = None
        if idempotency_key:
            for previous in self.repository.list_battles(idea_id, limit=500):
                previous_metadata = previous.get("retrieval_metadata") or {}
                if previous_metadata.get("idempotency_key") != idempotency_key:
                    continue
                if previous.get("status") == "COMPLETED":
                    return previous
                if previous.get("status") == "RUNNING":
                    pending_battle = previous
                    break
        content = idea.get("content", {})
        queries = [
            " ".join(filter(None, [content.get("problem"), content.get("research_question"), content.get("hypothesis")])),
            " ".join(filter(None, [content.get("novelty_claim"), content.get("minimal_methodological_delta"), "closest prior work alternative method limitation"])),
        ]
        packet, metadata = self._retrieve_packet(
            queries, project_id=project_id, top_k=top_k, mode=retrieval_mode,
            embedding_provider=embedding_provider, embedding_model=embedding_model,
            embedding_base_url=embedding_base_url, embedding_api_key=embedding_api_key,
            embedding_client=embedding_client,
        )
        self._require_multi_paper_evidence(packet, "BATTLE 对抗评审")
        support_model = _text(support_model or llm_model, 200)
        opposition_model = _text(opposition_model or llm_model, 200)
        judge_model = _text(judge_model or llm_model, 200)
        if idempotency_key:
            metadata["idempotency_key"] = str(idempotency_key)
        run = pending_battle or self.repository.start_battle(
            project_id=project_id, idea_id=idea_id, version_no=idea["version_no"],
            retrieval_mode=retrieval_mode, llm_provider=llm_provider,
            support_model=support_model, opposition_model=opposition_model,
            judge_model=judge_model, prompt_version=PROMPT_VERSION,
            evidence_packet=packet, retrieval_metadata=metadata,
        )
        try:
            client = chat_client or self._chat_client(llm_provider, llm_base_url, llm_api_key)
            raw = IdeaBattleWorkflow(client).execute(
                idea={"title": idea["title"], **content},
                evidence_packet=packet,
                support_model=support_model,
                opposition_model=opposition_model,
                judge_model=judge_model,
            )
            allowed = {item["evidence_id"] for item in packet["evidence"]}
            support, support_invalid = _validate_evidence_refs(raw["support"], allowed)
            opposition, opposition_invalid = _validate_evidence_refs(raw["opposition"], allowed)
            judge, judge_invalid = _validate_evidence_refs(raw["judge"], allowed)
            for key in ("arguments",):
                if not isinstance(support.get(key), list):
                    support[key] = []
            for key in ("counterarguments", "closest_prior_work"):
                if not isinstance(opposition.get(key), list):
                    opposition[key] = []
            if not isinstance(judge.get("decision_basis"), list):
                judge["decision_basis"] = []
            scores = judge.get("scores", {}) if isinstance(judge.get("scores"), dict) else {}
            scores = {key: _clamp_score(scores.get(key, 0)) for key in WEIGHTS}
            weighted = round(sum(scores[key] * WEIGHTS[key] for key in WEIGHTS), 3)
            verdict = _text(judge.get("verdict"), 80).upper()
            if verdict not in {"PROMISING", "REVISE", "REJECT", "INSUFFICIENT_EVIDENCE"}:
                verdict = "INSUFFICIENT_EVIDENCE"
            invalid_ids = sorted(set(support_invalid + opposition_invalid + judge_invalid))
            uncited_claims = (
                _count_uncited_claims(support, ("arguments",))
                + _count_uncited_claims(opposition, ("counterarguments", "closest_prior_work"))
                + _count_uncited_claims(judge, ("decision_basis",))
            )
            valid_reference_count = sum(
                len(item.get("evidence_ids", []))
                for group, field in ((support, "arguments"), (opposition, "counterarguments"), (judge, "decision_basis"))
                for item in (group.get(field, []) if isinstance(group.get(field, []), list) else [])
                if isinstance(item, dict)
            )
            citation_integrity = {
                "valid": not invalid_ids and uncited_claims == 0 and valid_reference_count > 0,
                "invalid_evidence_ids": invalid_ids,
                "uncited_claim_count": uncited_claims,
                "valid_reference_count": valid_reference_count,
                "allowed_evidence_ids": sorted(allowed),
            }
            judge["verdict"] = verdict
            judge["scores"] = scores
            judge["weighted_score_0_to_5"] = weighted
            judge["score_weights"] = WEIGHTS
            judge["citation_integrity"] = citation_integrity
            judge["verified_scientific_conclusion"] = False
            judge["status"] = "MODEL_JUDGMENT_PENDING_HUMAN_REVIEW"
            if not citation_integrity["valid"]:
                judge["review_warning"] = "存在无效引用或缺少证据编号的论据；必须先人工核查原文。"
            result = self.repository.complete_battle(
                run["id"], support=support, opposition=opposition, judge=judge,
                evidence_packet=packet, retrieval_metadata=metadata,
            )
            return result
        except Exception as exc:
            self.repository.fail_battle(run["id"], f"{type(exc).__name__}: {exc}")
            raise

    def decide_idea(self, idea_id: str, *, version_no: int, decision: str,
                    reviewer: str = "LOCAL_USER", reason: str = "",
                    battle_run_id: str | None = None) -> dict:
        return self.repository.record_human_decision(
            idea_id=idea_id, version_no=version_no, decision=decision,
            reviewer=reviewer, reason=reason, battle_run_id=battle_run_id,
        )

    def get_idea(self, idea_id: str) -> dict | None:
        return self.repository.get_idea(idea_id)

    def list_ideas(self, project_id: str, *, limit: int = 200) -> list[dict]:
        return self.repository.list_ideas(project_id, limit=limit)

    def list_versions(self, idea_id: str) -> list[dict]:
        return self.repository.list_versions(idea_id)

    def list_battles(self, idea_id: str, *, limit: int = 100) -> list[dict]:
        return self.repository.list_battles(idea_id, limit=limit)

    def list_decisions(self, idea_id: str) -> list[dict]:
        return self.repository.list_decisions(idea_id)
