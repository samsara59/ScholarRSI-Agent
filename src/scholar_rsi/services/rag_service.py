"""P4 RAG service: chunking, keyword/vector/hybrid retrieval and evidence packets.

RAG results are research aids, not verified scientific facts. Generated
cross-paper synthesis is always marked as requiring human review.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import uuid
from datetime import datetime, timezone

from scholar_rsi.adapters.llm.embedding_clients import (
    OllamaEmbeddingClient,
    OpenAICompatibleEmbeddingClient,
)
from scholar_rsi.adapters.llm.literature_clients import (
    OllamaChatClient,
    OpenAICompatibleChatClient,
)
from scholar_rsi.storage.rag_repository import RAGRepository


CHUNKER_VERSION = "boundary-char-v1"
DEFAULT_CHUNK_SIZE = 1400
DEFAULT_OVERLAP = 180


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _search_tokens(text: str) -> list[str]:
    """Create FTS-safe English tokens and CJK bigrams without external NLP."""
    tokens: list[str] = []
    for segment in re.findall(r"[A-Za-z0-9]+|[\u3400-\u9fff]+", text.casefold()):
        if re.fullmatch(r"[A-Za-z0-9]+", segment):
            if len(segment) >= 2:
                tokens.append(segment)
            continue
        if len(segment) == 1:
            tokens.append(segment)
        else:
            tokens.extend(segment[index:index + 2] for index in range(len(segment) - 1))
    # Preserve order while avoiding an inflated score from repeated terms.
    return list(dict.fromkeys(token for token in tokens if token))


def _split_section(
    content: str, *, chunk_size: int, overlap: int,
) -> list[dict]:
    if chunk_size < 100:
        raise ValueError("chunk_size 不能小于 100")
    if overlap < 0 or overlap >= chunk_size:
        raise ValueError("overlap 必须大于等于 0 且小于 chunk_size")
    text = str(content or "")
    if not text.strip():
        return []
    chunks = []
    start = 0
    length = len(text)
    while start < length:
        hard_end = min(start + chunk_size, length)
        end = hard_end
        if hard_end < length:
            floor = start + int(chunk_size * 0.58)
            boundaries = [
                text.rfind("\n\n", floor, hard_end),
                text.rfind("\n", floor, hard_end),
                text.rfind(". ", floor, hard_end),
                text.rfind("。", floor, hard_end),
                text.rfind("; ", floor, hard_end),
                text.rfind("；", floor, hard_end),
            ]
            boundary = max(boundaries)
            if boundary >= floor:
                end = boundary + (2 if text[boundary:boundary + 2] in {". ", "\n\n", "; "} else 1)

        raw = text[start:end]
        left_trim = len(raw) - len(raw.lstrip())
        right_trimmed = raw.rstrip()
        piece = right_trimmed[left_trim:]
        if piece:
            actual_start = start + left_trim
            actual_end = actual_start + len(piece)
            chunks.append({
                "content": piece,
                "char_start": actual_start,
                "char_end": actual_end,
            })
        if end >= length:
            break
        next_start = max(start + 1, end - overlap)
        if next_start <= start:
            next_start = end
        start = next_start
    return chunks


def _cosine(left: list[float], right: list[float]) -> float:
    if len(left) != len(right) or not left:
        return -1.0
    dot = sum(a * b for a, b in zip(left, right))
    left_norm = math.sqrt(sum(a * a for a in left))
    right_norm = math.sqrt(sum(b * b for b in right))
    if left_norm == 0 or right_norm == 0:
        return -1.0
    return dot / (left_norm * right_norm)


def _validate_vectors(vectors: list[list[float]], expected: int) -> list[list[float]]:
    if not isinstance(vectors, list) or len(vectors) != expected:
        raise ValueError("Embedding 返回数量与输入文本数量不一致")
    dimension = None
    result = []
    for vector in vectors:
        if not isinstance(vector, (list, tuple)) or not vector:
            raise ValueError("Embedding 向量为空")
        values = [float(x) for x in vector]
        if not all(math.isfinite(x) for x in values):
            raise ValueError("Embedding 向量包含 NaN 或 Inf")
        if dimension is None:
            dimension = len(values)
        elif len(values) != dimension:
            raise ValueError("Embedding 向量维度不一致")
        result.append(values)
    return result


class RAGService:
    def __init__(self, database, literature_repository=None):
        self.database = database
        self.repository = RAGRepository(database)
        self.literature_repository = literature_repository

    @staticmethod
    def _make_embedding_client(provider: str, base_url: str | None, api_key: str | None):
        provider = (provider or "").strip().lower()
        if provider == "ollama":
            return OllamaEmbeddingClient(base_url or "http://127.0.0.1:11434")
        if provider in {"openai", "openai_compatible", "api"}:
            return OpenAICompatibleEmbeddingClient(base_url=base_url, api_key=api_key)
        raise ValueError(f"不支持的 Embedding 提供方：{provider}")

    @staticmethod
    def _make_chat_client(provider: str, base_url: str | None, api_key: str | None):
        provider = (provider or "").strip().lower()
        if provider == "codex":
            from scholar_rsi.adapters.codex import CodexClient
            return CodexClient()
        if provider == "ollama":
            return OllamaChatClient(base_url or "http://127.0.0.1:11434")
        if provider in {"openai", "openai_compatible", "api"}:
            return OpenAICompatibleChatClient(base_url=base_url, api_key=api_key)
        raise ValueError(f"不支持的 LLM 提供方：{provider}")

    def _source(self, source_id: str) -> dict:
        if self.literature_repository is None:
            raise RuntimeError("RAGService 未连接 LiteratureRepository")
        source = self.literature_repository.get_source(source_id)
        if source is None:
            raise KeyError(source_id)
        return source

    def index_source(
        self,
        source_id: str,
        *,
        embedding_provider: str | None = None,
        embedding_model: str = "",
        base_url: str | None = None,
        api_key: str | None = None,
        embedding_client=None,
        chunk_size: int = DEFAULT_CHUNK_SIZE,
        overlap: int = DEFAULT_OVERLAP,
        force: bool = False,
        batch_size: int = 32,
    ) -> dict:
        source = self._source(source_id)
        parse_run = self.literature_repository.latest_parse_run(source_id)
        if not parse_run or parse_run.get("status") != "PARSED":
            raise ValueError("该文献尚未完成解析，不能建立 RAG 索引")
        sections = self.literature_repository.list_sections(source_id, parse_run["id"])
        if not sections:
            raise ValueError("解析版本没有正文段落，不能建立 RAG 索引")

        provider = (embedding_provider or "none").strip().lower()
        model = embedding_model.strip() if provider != "none" else ""
        if provider != "none" and not model:
            raise ValueError("启用向量索引时必须提供 Embedding 模型名称")
        if provider == "none" and embedding_client is not None:
            raise ValueError("传入 embedding_client 时必须同时指定 provider 和 model")

        existing = self.repository.find_completed_index_run(
            source_id=source_id,
            parse_run_id=parse_run["id"],
            chunker_version=CHUNKER_VERSION,
            chunk_size=chunk_size,
            overlap=overlap,
            embedding_provider=provider,
            embedding_model=model,
        )
        if existing and not force:
            return {
                "status": "REUSED",
                "source_id": source_id,
                "index_run_id": existing["id"],
                "chunk_count": existing["chunk_count"],
                "embedding_provider": provider,
                "embedding_model": model,
            }

        prepared = []
        for section in sections:
            section_chunks = _split_section(
                section.get("content", ""),
                chunk_size=int(chunk_size),
                overlap=int(overlap),
            )
            for chunk_index, item in enumerate(section_chunks):
                content = item["content"]
                prepared.append({
                    "id": str(uuid.uuid4()),
                    "section_id": section["id"],
                    "chunk_index": chunk_index,
                    "heading": section.get("heading", ""),
                    "section_type": section.get("section_type", "OTHER"),
                    "content": content,
                    "content_hash": _sha256_text(content),
                    "char_start": item["char_start"],
                    "char_end": item["char_end"],
                    "page_start": section.get("page_start"),
                    "page_end": section.get("page_end"),
                    "locator": section.get("locator", {}),
                    "search_text": " ".join(_search_tokens(
                        " ".join([
                            source.get("title", ""),
                            section.get("heading", ""),
                            content,
                        ])
                    )),
                    "source_title": source.get("title", ""),
                })
        if not prepared:
            raise ValueError("文献正文为空，无法生成检索分块")

        run_id = self.repository.create_index_run(
            project_id=source["project_id"],
            source_id=source_id,
            parse_run_id=parse_run["id"],
            chunker_version=CHUNKER_VERSION,
            chunk_size=chunk_size,
            overlap=overlap,
            embedding_provider=provider,
            embedding_model=model,
        )
        embeddings = []
        try:
            if provider != "none":
                client = embedding_client or self._make_embedding_client(
                    provider, base_url, api_key
                )
                if not hasattr(client, "embed"):
                    raise TypeError("Embedding client 必须实现 embed(texts, model=...)")
                for start in range(0, len(prepared), max(1, int(batch_size))):
                    batch = prepared[start:start + max(1, int(batch_size))]
                    vectors = _validate_vectors(
                        client.embed(
                            [item["content"] for item in batch],
                            model=model,
                        ),
                        len(batch),
                    )
                    for item, vector in zip(batch, vectors):
                        vector_json = json.dumps(vector, separators=(",", ":"))
                        embeddings.append({
                            "chunk_id": item["id"],
                            "provider": provider,
                            "model": model,
                            "dimensions": len(vector),
                            "vector": vector,
                            "vector_sha256": hashlib.sha256(
                                vector_json.encode("utf-8")
                            ).hexdigest(),
                        })
            completed = self.repository.complete_index_run(
                run_id, chunks=prepared, embeddings=embeddings
            )
            return {
                "status": completed["status"],
                "source_id": source_id,
                "index_run_id": run_id,
                "chunk_count": len(prepared),
                "embedding_count": len(embeddings),
                "embedding_provider": provider,
                "embedding_model": model,
            }
        except Exception as exc:
            self.repository.fail_index_run(
                run_id, f"{type(exc).__name__}: {exc}"
            )
            raise

    def index_project(
        self,
        project_id: str,
        *,
        embedding_provider: str | None = None,
        embedding_model: str = "",
        base_url: str | None = None,
        api_key: str | None = None,
        embedding_client=None,
        chunk_size: int = DEFAULT_CHUNK_SIZE,
        overlap: int = DEFAULT_OVERLAP,
        force: bool = False,
    ) -> dict:
        if not project_id:
            raise ValueError("project_id 不能为空")
        sources = self.repository.list_parsed_sources(project_id)
        completed, failed = [], []
        for source in sources:
            try:
                result = self.index_source(
                    source["id"],
                    embedding_provider=embedding_provider,
                    embedding_model=embedding_model,
                    base_url=base_url,
                    api_key=api_key,
                    embedding_client=embedding_client,
                    chunk_size=chunk_size,
                    overlap=overlap,
                    force=force,
                )
                completed.append(result)
            except Exception as exc:
                failed.append({
                    "source_id": source["id"],
                    "title": source["title"],
                    "error": f"{type(exc).__name__}: {exc}",
                })
        return {
            "project_id": project_id,
            "parsed_sources": len(sources),
            "completed": completed,
            "failed": failed,
            "status": "COMPLETED" if not failed else "PARTIAL",
            "index_status": self.repository.index_status(project_id),
        }

    def index_status(self, project_id: str) -> dict:
        return self.repository.index_status(project_id)

    def search(
        self,
        query: str,
        *,
        project_id: str,
        top_k: int = 8,
        mode: str = "hybrid",
        embedding_provider: str | None = None,
        embedding_model: str = "",
        base_url: str | None = None,
        api_key: str | None = None,
        embedding_client=None,
        rrf_k: int = 60,
    ) -> dict:
        query = str(query or "").strip()
        if not query:
            raise ValueError("检索问题不能为空")
        if not project_id:
            raise ValueError("必须指定当前科研项目")
        top_k = max(1, min(int(top_k), 50))
        mode = mode.strip().lower()
        if mode not in {"keyword", "vector", "hybrid"}:
            raise ValueError("mode 只能是 keyword、vector 或 hybrid")

        terms = _search_tokens(query)
        match_query = " OR ".join(f'"{term.replace(chr(34), "")}"' for term in terms)
        lexical = (
            self.repository.lexical_search(
                project_id, match_query, terms, limit=max(top_k * 5, 40)
            )
            if mode in {"keyword", "hybrid"} else []
        )

        vector_ranked = []
        warnings = []
        if mode in {"vector", "hybrid"}:
            provider = (embedding_provider or "").strip().lower()
            model = embedding_model.strip()
            if not provider or not model:
                if mode == "vector":
                    raise ValueError("向量检索需要指定 Embedding 提供方和模型")
                warnings.append("未配置 Embedding 提供方或模型，本次使用关键词检索。")
            else:
                candidates = self.repository.vector_candidates(
                    project_id, provider, model
                )
                if not candidates:
                    if mode == "vector":
                        raise ValueError(
                            f"当前项目没有 {provider}/{model} 的向量索引，请先建立向量索引。"
                        )
                    warnings.append(
                        f"当前项目没有 {provider}/{model} 的向量索引，本次使用关键词检索。"
                    )
                else:
                    try:
                        client = embedding_client or self._make_embedding_client(
                            provider, base_url, api_key
                        )
                        query_vector = _validate_vectors(
                            client.embed([query], model=model), 1
                        )[0]
                        dimensions = {
                            len(item.get("vector", [])) for item in candidates
                            if item.get("vector")
                        }
                        if dimensions and dimensions != {len(query_vector)}:
                            raise ValueError(
                                "查询向量维度与已存索引不一致；请使用相同模型重新建立向量索引。"
                            )
                        scored = []
                        for item in candidates:
                            score = _cosine(query_vector, item.get("vector", []))
                            if score >= 0:
                                item["vector_score"] = score
                                scored.append(item)
                        scored.sort(
                            key=lambda item: (-item["vector_score"], item["source_title"])
                        )
                        for rank, item in enumerate(scored[:max(top_k * 5, 40)], 1):
                            item["vector_rank"] = rank
                            vector_ranked.append(item)
                    except Exception as exc:
                        if mode == "vector":
                            raise
                        warnings.append(
                            f"向量检索失败，已退回关键词检索：{type(exc).__name__}: {exc}"
                        )

        fused: dict[str, dict] = {}
        for rank, item in enumerate(lexical, 1):
            current = fused.setdefault(item["id"], dict(item))
            current["lexical_rank"] = rank
            current["lexical_score"] = item.get("lexical_raw_score", 0.0)
            current["retrieval_score"] = current.get("retrieval_score", 0.0) + (
                1.0 / (rrf_k + rank)
            ) * (0.5 if mode == "hybrid" and vector_ranked else 1.0)
        for rank, item in enumerate(vector_ranked, 1):
            current = fused.setdefault(item["id"], dict(item))
            current["vector_rank"] = rank
            current["vector_score"] = item.get("vector_score", 0.0)
            current["retrieval_score"] = current.get("retrieval_score", 0.0) + (
                1.0 / (rrf_k + rank)
            ) * (0.5 if mode == "hybrid" else 1.0)

        results = sorted(
            fused.values(),
            key=lambda item: (
                -item.get("retrieval_score", 0.0),
                item.get("source_title", ""),
                item.get("chunk_index", 0),
            ),
        )[:top_k]

        for index, item in enumerate(results, 1):
            item["citation_id"] = f"S{index}"
            item["page_label"] = (
                str(item["page_start"])
                if item.get("page_start") == item.get("page_end")
                and item.get("page_start") is not None
                else (
                    f"{item.get('page_start') or '?'}–{item.get('page_end') or '?'}"
                )
            )
            item["evidence_locator"] = {
                "source_id": item["source_id"],
                "parse_run_id": item["parse_run_id"],
                "section_id": item["section_id"],
                "chunk_id": item["id"],
                "heading": item.get("heading", ""),
                "page_start": item.get("page_start"),
                "page_end": item.get("page_end"),
                "char_start": item.get("char_start"),
                "char_end": item.get("char_end"),
                "locator": item.get("locator", {}),
            }

        actual_mode = (
            "hybrid" if lexical and vector_ranked
            else "vector" if vector_ranked
            else "keyword"
        )
        return {
            "project_id": project_id,
            "query": query,
            "requested_mode": mode,
            "actual_mode": actual_mode,
            "top_k": top_k,
            "warnings": warnings,
            "result_count": len(results),
            "results": results,
            "generated_at": _now(),
        }

    @staticmethod
    def build_evidence_packet(search_result: dict) -> dict:
        evidence = []
        for item in search_result.get("results", []):
            evidence.append({
                "evidence_id": item["citation_id"],
                "source_id": item["source_id"],
                "source_title": item["source_title"],
                "doi": item.get("source_doi", ""),
                "parse_run_id": item["parse_run_id"],
                "section_id": item["section_id"],
                "section": item.get("heading", ""),
                "page_start": item.get("page_start"),
                "page_end": item.get("page_end"),
                "chunk_id": item["id"],
                "quote": item["content"],
                "locator": item.get("locator", {}),
            })
        return {
            "query": search_result.get("query", ""),
            "project_id": search_result.get("project_id", ""),
            "evidence": evidence,
        }

    def synthesize(
        self,
        query: str,
        *,
        project_id: str,
        embedding_provider: str | None = None,
        embedding_model: str = "",
        embedding_base_url: str | None = None,
        embedding_api_key: str | None = None,
        embedding_client=None,
        llm_provider: str = "codex",
        llm_model: str = "codex",
        llm_base_url: str | None = None,
        llm_api_key: str | None = None,
        llm_client=None,
        top_k: int = 12,
        require_cross_paper: bool = True,
    ) -> dict:
        retrieved = self.search(
            query,
            project_id=project_id,
            top_k=top_k,
            mode="hybrid",
            embedding_provider=embedding_provider,
            embedding_model=embedding_model,
            base_url=embedding_base_url,
            api_key=embedding_api_key,
            embedding_client=embedding_client,
        )
        packet = self.build_evidence_packet(retrieved)
        source_ids = {item["source_id"] for item in packet["evidence"]}
        if not packet["evidence"]:
            raise ValueError("没有检索到可用于综合分析的原文证据")
        if require_cross_paper and len(source_ids) < 2:
            raise ValueError(
                "跨论文综合至少需要检索到两篇不同文献；请扩大 top_k 或调整检索问题。"
            )

        client = llm_client or self._make_chat_client(
            llm_provider, llm_base_url, llm_api_key
        )
        system = (
            "你是科研证据综合助手。只能使用给定证据，不得补充外部事实。"
            "区分支持、矛盾、限定和无法判断。每条结论必须引用 evidence_id。"
            "证据不足时明确写出不足，不得编造来源。只返回合法 JSON。"
        )
        prompt = {
            "task": "跨论文证据综合",
            "research_question": query,
            "rules": [
                "不得把相关性写成因果关系。",
                "不得把单篇论文结果概括为领域共识。",
                "不同论文结论冲突时必须并列呈现，不得擅自消解。",
                "每条 claim 的 evidence_ids 只能使用输入中已有的 evidence_id。",
                "不能由证据支持的观点必须标记为 UNRESOLVED。",
                "不要声称这些证据已经验证了用户自己的实验或方法。",
            ],
            "output_schema": {
                "synthesis": "简要综合，不超过 500 字",
                "claims": [{
                    "claim": "可核查的综合陈述",
                    "relation": "SUPPORTS|CONTRADICTS|QUALIFIES|UNRESOLVED",
                    "evidence_ids": ["S1", "S2"],
                    "reasoning": "证据之间的关系与边界",
                }],
                "disagreements": ["论文之间存在的差异"],
                "limitations": ["证据局限"],
            },
            "evidence": packet["evidence"],
        }
        raw = client.complete(
            system=system,
            prompt=json.dumps(prompt, ensure_ascii=False),
            model=llm_model,
        )
        cleaned = raw.strip()
        if cleaned.startswith("```"):
            cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned, flags=re.I)
        try:
            payload = json.loads(cleaned)
        except json.JSONDecodeError as exc:
            raise ValueError(f"综合模型没有返回合法 JSON：{exc}") from exc
        if not isinstance(payload, dict) or not isinstance(payload.get("claims", []), list):
            raise ValueError("综合模型返回结构无效：claims 必须是数组")

        allowed = {item["evidence_id"]: item for item in packet["evidence"]}
        checked_claims = []
        for raw_claim in payload.get("claims", []):
            if not isinstance(raw_claim, dict):
                continue
            requested_ids = raw_claim.get("evidence_ids", [])
            if not isinstance(requested_ids, list):
                requested_ids = []
            valid_ids = list(dict.fromkeys(
                str(value) for value in requested_ids if str(value) in allowed
            ))
            invalid_ids = [
                str(value) for value in requested_ids if str(value) not in allowed
            ]
            relation = str(raw_claim.get("relation", "UNRESOLVED")).upper()
            if relation not in {"SUPPORTS", "CONTRADICTS", "QUALIFIES", "UNRESOLVED"}:
                relation = "UNRESOLVED"
            checked_claims.append({
                "claim": str(raw_claim.get("claim", "")).strip(),
                "relation": relation,
                "evidence_ids": valid_ids,
                "citations": [allowed[value] for value in valid_ids],
                "invalid_evidence_ids": invalid_ids,
                "evidence_status": (
                    "CITATIONS_VALID" if valid_ids and not invalid_ids
                    else "UNSUPPORTED_OR_INVALID_CITATION"
                ),
                "reasoning": str(raw_claim.get("reasoning", "")).strip(),
                "verified_fact": False,
            })

        result = {
            "status": "MODEL_SYNTHESIS_PENDING_HUMAN_REVIEW",
            "verified_fact": False,
            "project_id": project_id,
            "query": query,
            "synthesis": str(payload.get("synthesis", "")).strip(),
            "claims": checked_claims,
            "disagreements": payload.get("disagreements", []),
            "limitations": payload.get("limitations", []),
            "retrieval": {
                "actual_mode": retrieved["actual_mode"],
                "warnings": retrieved["warnings"],
                "result_count": retrieved["result_count"],
            },
            "evidence_packet": packet,
            "generated_at": _now(),
        }
        result["synthesis_id"] = self.repository.save_synthesis(
            project_id=project_id,
            query=query,
            llm_provider=llm_provider,
            llm_model=llm_model,
            retrieval_mode=retrieved["actual_mode"],
            result=result,
        )
        return result
