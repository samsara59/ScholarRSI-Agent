from __future__ import annotations

import json
import difflib
import hashlib
import re

from scholar_rsi.storage.manuscript_repository import ManuscriptRepository
from scholar_rsi.services.prompt_registry import DEFAULT_PROMPTS


PROMPT_VERSION = DEFAULT_PROMPTS["writing.system_prompt"]["version"]
ACADEMIC_WRITING_SYSTEM_PROMPT = DEFAULT_PROMPTS["writing.system_prompt"]["content"]
CITATION_RE = re.compile(r"\[(S\d+)\]")


class ManuscriptService:
    """P7 manuscript application service."""

    def __init__(
        self,
        database,
        literature_repository=None,
        rag_service=None,
        critic_service=None,
    ):
        self.database = database
        self.literature_repository = literature_repository
        self.rag = rag_service
        self.critic_service = critic_service
        self.repository = ManuscriptRepository(database)
        self.prompt_registry = None

    def _active_writing_prompt(self):
        if self.prompt_registry is not None:
            return self.prompt_registry.get_active("writing.system_prompt")
        return {
            "version": PROMPT_VERSION,
            "content": ACADEMIC_WRITING_SYSTEM_PROMPT,
        }

    def migrate_legacy_artifacts(self):
        return self.repository.migrate_legacy_artifacts()

    def create_manuscript(self, **kwargs):
        return self.repository.create_manuscript(**kwargs)

    def list_manuscripts(self, project_id, limit=200):
        return self.repository.list_manuscripts(
            project_id, limit=limit
        )

    def get_manuscript(self, manuscript_id):
        return self.repository.get_manuscript(manuscript_id)

    def update_manuscript(self, manuscript_id, **fields):
        return self.repository.update_manuscript(
            manuscript_id, **fields
        )

    def update_profile(
        self,
        manuscript_id,
        *,
        target_venue=None,
        language=None,
        citation_style=None,
        profile=None,
    ):
        current = self.repository.get_manuscript(manuscript_id)

        if current is None:
            raise KeyError(manuscript_id)

        merged = dict(current.get("profile") or {})
        if profile:
            merged.update(profile)

        return self.repository.update_manuscript(
            manuscript_id,
            target_venue=(
                current["target_venue"]
                if target_venue is None else target_venue
            ),
            language=(
                current["language"]
                if language is None else language
            ),
            citation_style=(
                current["citation_style"]
                if citation_style is None else citation_style
            ),
            profile=merged,
        )

    def list_section_versions(self, manuscript_id, section_key):
        manuscript = self.repository.get_manuscript(manuscript_id)

        if manuscript is None:
            raise KeyError(manuscript_id)

        section = next(
            (
                item for item in manuscript["sections"]
                if item["section_key"] == section_key
                or item["id"] == section_key
            ),
            None,
        )

        if section is None:
            raise KeyError(section_key)

        return self.repository.list_section_versions(
            manuscript_id,
            section["id"],
        )

    def list_manuscript_versions(self, manuscript_id):
        return self.repository.list_manuscript_versions(
            manuscript_id
        )

    def save_section_version(
        self,
        manuscript_id,
        section_key,
        content,
        *,
        expected_version,
        source_type="HUMAN",
        change_reason="",
        evidence_items=None,
        strict_citations=False,
    ):
        content = str(content or "")
        evidence_items = list(evidence_items or [])
        if strict_citations:
            allowed = {
                str(item.get("citation_id") or "").strip()
                for item in evidence_items
                if str(item.get("citation_id") or "").strip()
            }
            mentioned = set(CITATION_RE.findall(content))
            invalid = sorted(mentioned - allowed)
            if invalid:
                raise ValueError(
                    "正文包含无法映射到检索证据的引用编号："
                    + ", ".join(invalid)
                )
            if "[UNVERIFIED_CITATION]" in content:
                raise ValueError("正文包含未核验引用标记，不能保存为已溯源版本")
        return self.repository.save_section_version(
            manuscript_id=manuscript_id,
            section_key=section_key,
            content=content,
            expected_version=expected_version,
            source_type=source_type,
            change_reason=change_reason,
            evidence_items=evidence_items,
        )

    def compare_section_versions(
        self, manuscript_id, section_key, version_a, version_b
    ):
        """Compare two immutable section versions without changing either one."""
        versions = self.list_section_versions(manuscript_id, section_key)
        by_number = {int(item["version_no"]): item for item in versions}
        left_no, right_no = int(version_a), int(version_b)
        if left_no not in by_number or right_no not in by_number:
            raise KeyError(f"章节版本不存在：V{left_no} 或 V{right_no}")
        left = str(by_number[left_no].get("content") or "")
        right = str(by_number[right_no].get("content") or "")
        left_lines, right_lines = left.splitlines(), right.splitlines()
        matcher = difflib.SequenceMatcher(None, left_lines, right_lines)
        added = removed = 0
        for tag, i1, i2, j1, j2 in matcher.get_opcodes():
            if tag in {"insert", "replace"}:
                added += j2 - j1
            if tag in {"delete", "replace"}:
                removed += i2 - i1
        diff = "\n".join(difflib.unified_diff(
            left_lines, right_lines,
            fromfile=f"V{left_no}", tofile=f"V{right_no}", lineterm="",
        ))
        return {
            "manuscript_id": manuscript_id,
            "section_key": section_key,
            "version_a": left_no,
            "version_b": right_no,
            "similarity": difflib.SequenceMatcher(None, left, right).ratio(),
            "added_lines": added,
            "removed_lines": removed,
            "sha256_a": hashlib.sha256(left.encode("utf-8")).hexdigest(),
            "sha256_b": hashlib.sha256(right.encode("utf-8")).hexdigest(),
            "diff": diff,
        }

    def compare_manuscript_versions(self, manuscript_id, version_a, version_b):
        """Compare complete manuscript snapshots section by section."""
        versions = self.list_manuscript_versions(manuscript_id)
        by_number = {int(item["version_no"]): item for item in versions}
        left_no, right_no = int(version_a), int(version_b)
        if left_no not in by_number or right_no not in by_number:
            raise KeyError(f"稿件版本不存在：V{left_no} 或 V{right_no}")
        left_sections = {
            str(item.get("section_key") or item.get("key") or item.get("title")): item
            for item in (by_number[left_no].get("snapshot") or {}).get("sections", [])
        }
        right_sections = {
            str(item.get("section_key") or item.get("key") or item.get("title")): item
            for item in (by_number[right_no].get("snapshot") or {}).get("sections", [])
        }
        section_results = []
        for key in sorted(set(left_sections) | set(right_sections)):
            left = str(left_sections.get(key, {}).get("content") or "")
            right = str(right_sections.get(key, {}).get("content") or "")
            section_results.append({
                "section_key": key,
                "similarity": difflib.SequenceMatcher(None, left, right).ratio(),
                "changed": left != right,
                "diff": "\n".join(difflib.unified_diff(
                    left.splitlines(), right.splitlines(),
                    fromfile=f"V{left_no}:{key}",
                    tofile=f"V{right_no}:{key}", lineterm="",
                )),
            })
        return {
            "manuscript_id": manuscript_id,
            "version_a": left_no,
            "version_b": right_no,
            "changed_section_count": sum(item["changed"] for item in section_results),
            "sections": section_results,
        }

    def list_references(self, manuscript_id):
        return self.repository.list_references(manuscript_id)

    def list_evidence_links(self, manuscript_id, section_id=None):
        return self.repository.list_evidence_links(
            manuscript_id, section_id
        )

    def get_citation_provenance(self, manuscript_id, section_key=None):
        """Return persisted citation-to-source/chunk/page provenance."""
        manuscript = self.repository.get_manuscript(manuscript_id)
        if manuscript is None:
            raise KeyError(manuscript_id)
        section = None
        if section_key is not None:
            section = next((item for item in manuscript["sections"]
                            if item["section_key"] == section_key or item["id"] == section_key), None)
            if section is None:
                raise KeyError(section_key)
        params = [manuscript_id]
        section_clause = ""
        if section is not None:
            section_clause = " AND mel.section_id=?"
            params.append(section["id"])
        with self.database.read() as conn:
            rows = conn.execute(
                """SELECT mr.citation_key,mr.source_id,ms.section_key,ms.title AS section_title,
                          ls.title AS source_title,ls.doi,ls.publication,ls.publication_year,
                          mel.chunk_id,mel.parse_run_id,mel.heading,mel.quote,
                          mel.page_start,mel.page_end,mel.locator_json,pr.status AS parse_status,
                          lc.project_id AS chunk_project_id,ls.project_id AS source_project_id
                   FROM manuscript_evidence_links mel
                   JOIN manuscript_references mr ON mr.id=mel.reference_id
                   JOIN manuscript_sections ms ON ms.id=mel.section_id
                   JOIN manuscripts m ON m.id=mr.manuscript_id
                   JOIN literature_sources ls ON ls.id=mr.source_id
                   LEFT JOIN literature_chunks lc ON lc.id=mel.chunk_id
                   LEFT JOIN literature_parse_runs pr ON pr.id=mel.parse_run_id
                   WHERE m.id=?""" + section_clause +
                " ORDER BY ms.position,ms.section_key,mr.citation_key,mel.created_at",
                params,
            ).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            try:
                item["locator"] = json.loads(item.pop("locator_json") or "{}")
            except (TypeError, json.JSONDecodeError):
                item["locator"] = {}
            result.append(item)
        return result

    def audit_citations(self, manuscript_id):
        """Audit citation markers, bibliography keys and stored evidence links."""
        manuscript = self.repository.get_manuscript(manuscript_id)
        if manuscript is None:
            raise KeyError(manuscript_id)
        references = self.repository.list_references(manuscript_id)
        reference_keys = {str(item["citation_key"]) for item in references}
        findings = []
        total_markers = 0
        for section in manuscript.get("sections", []):
            content = str(section.get("content") or "")
            keys = re.findall(r"\[@([A-Za-z0-9_.:-]+)\]", content)
            raw_markers = CITATION_RE.findall(content)
            unverified_count = content.count("[UNVERIFIED_CITATION]")
            total_markers += len(keys) + len(raw_markers) + unverified_count
            missing = sorted(set(keys) - reference_keys)
            if raw_markers or unverified_count or missing:
                findings.append({
                    "section_key": section["section_key"],
                    "status": "BLOCK",
                    "unmapped_citation_ids": sorted(set(raw_markers)),
                    "unverified_marker_count": unverified_count,
                    "missing_reference_keys": missing,
                })
        provenance = self.get_citation_provenance(manuscript_id)
        stale = [item for item in provenance if (
            item.get("parse_status") != "PARSED"
            or item.get("chunk_project_id") != manuscript["project_id"]
            or item.get("source_project_id") != manuscript["project_id"]
        )]
        if stale:
            findings.append({
                "status": "BLOCK",
                "issue": "STALE_OR_CROSS_PROJECT_EVIDENCE",
                "count": len(stale),
                "citation_keys": sorted({item["citation_key"] for item in stale}),
            })
        linked_keys = {item["citation_key"] for item in provenance if item.get("parse_status") == "PARSED"}
        ungrounded_refs = sorted(reference_keys - linked_keys)
        if ungrounded_refs:
            findings.append({
                "status": "WARN",
                "issue": "REFERENCE_WITHOUT_SECTION_EVIDENCE_LINK",
                "citation_keys": ungrounded_refs,
            })
        status = "BLOCK" if any(item.get("status") == "BLOCK" for item in findings) else (
            "WARN" if findings else "PASS"
        )
        return {
            "manuscript_id": manuscript_id,
            "project_id": manuscript["project_id"],
            "status": status,
            "reference_count": len(references),
            "evidence_link_count": len(provenance),
            "citation_marker_count": total_markers,
            "findings": findings,
        }

    def audit_project_citations(self, project_id):
        manuscripts = self.list_manuscripts(project_id, limit=5000)
        reports = [self.audit_citations(item["id"]) for item in manuscripts]
        counts = {status: sum(1 for item in reports if item["status"] == status)
                  for status in ("PASS", "WARN", "BLOCK")}
        return {
            "project_id": project_id,
            "manuscript_count": len(reports),
            "status_counts": counts,
            "status": "BLOCK" if counts["BLOCK"] else ("WARN" if counts["WARN"] else "PASS"),
            "manuscripts": reports,
        }

    def list_revision_tasks(self, project_id, manuscript_id=None, status=None):
        if self.critic_service is None:
            raise RuntimeError("P8 CriticService 未连接")
        return self.critic_service.list_revision_tasks(
            project_id, manuscript_id=manuscript_id, status=status
        )

    def generate_revision_for_task(self, task_id, *, generation_options=None,
                                   instructions=None):
        """Generate an evidence-grounded draft for a P8 revision task.

        The generated text is not committed. A human must inspect and explicitly
        complete the task through ``complete_revision_task``.
        """
        if self.critic_service is None:
            raise RuntimeError("P8 CriticService 未连接")
        task = self.critic_service.repository.get_revision_task(task_id)
        if task is None:
            raise KeyError(task_id)
        if task["status"] not in {"PROPOSED", "OPEN", "IN_PROGRESS", "NEEDS_REVIEW", "REOPENED"}:
            raise ValueError(f"当前修订任务状态不能生成草稿：{task['status']}")
        manuscript = self.repository.get_manuscript(task["manuscript_id"])
        if manuscript is None or manuscript["project_id"] != task["project_id"]:
            raise ValueError("修订任务关联的稿件不存在或项目不匹配")
        section = next((item for item in manuscript["sections"]
                        if item["section_key"] == task["section_key"]), None)
        if section is None:
            raise KeyError(task["section_key"])
        options = dict(generation_options or {})
        result = self.generate_section_draft(
            task["manuscript_id"], task["section_key"],
            str(instructions or task["description"] or task["title"]), task="REVISION",
            existing_text=section.get("content", ""), **options,
        )
        if task["status"] != "IN_PROGRESS":
            self.critic_service.update_revision_task(task_id, status="IN_PROGRESS")
        result["revision_task"] = {
            "id": task_id,
            "title": task["title"],
            "source_section_version_no": int(section["current_version_no"]),
            "status": "IN_PROGRESS",
        }
        return result

    def complete_revision_task(
        self, task_id, revised_content, *, resolution_note="",
        expected_section_version_no=None, evidence_items=None,
    ):
        if self.critic_service is None:
            raise RuntimeError("P8 CriticService 未连接")
        evidence_items = list(evidence_items or [])
        allowed = {
            str(item.get("citation_id") or "").strip()
            for item in evidence_items
            if str(item.get("citation_id") or "").strip()
        }
        invalid = sorted(set(CITATION_RE.findall(str(revised_content or ""))) - allowed)
        if invalid:
            raise ValueError(
                "修订正文包含无法映射到检索证据的引用编号："
                + ", ".join(invalid)
            )
        if "[UNVERIFIED_CITATION]" in str(revised_content or ""):
            raise ValueError("修订正文包含未核验引用标记，不能完成修订任务")
        return self.critic_service.resolve_revision_task(
            task_id,
            resolution_note=resolution_note,
            revised_content=revised_content,
            expected_section_version_no=expected_section_version_no,
            evidence_items=evidence_items,
        )

    def list_available_sources(self, project_id, limit=1000):
        if self.literature_repository is None:
            raise RuntimeError("LiteratureRepository 未连接")

        return self.literature_repository.list_sources(
            project_id, limit=limit
        )

    def add_reference(self, manuscript_id, source_id):
        if self.literature_repository is None:
            raise RuntimeError("LiteratureRepository 未连接")

        manuscript = self.repository.get_manuscript(manuscript_id)
        if manuscript is None:
            raise KeyError(manuscript_id)

        source = self.literature_repository.get_source(source_id)
        if source is None:
            raise KeyError(source_id)

        if source["project_id"] != manuscript["project_id"]:
            raise ValueError("文献不属于当前科研项目")

        citation_key = "ref_" + source_id[:8]

        return self.repository.add_reference(
            manuscript_id,
            source_id,
            citation_key,
        )

    @staticmethod
    def _parse_response(raw):
        raw = str(raw or "").strip()

        if raw.startswith("```"):
            raw = re.sub(
                r"^```(?:json)?\s*|\s*```$",
                "",
                raw,
                flags=re.IGNORECASE,
            ).strip()

        try:
            result = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ValueError(
                f"LLM 返回的 JSON 无效：{exc}"
            ) from exc

        if not isinstance(result, dict):
            raise ValueError("模型返回结果必须是 JSON 对象")

        return result

    def generate_section_draft(
        self,
        manuscript_id,
        section_key,
        instructions,
        *,
        task="GENERATION",
        existing_text="",
        top_k=8,
        retrieval_mode="hybrid",
        llm_provider="codex",
        llm_model="codex",
        llm_base_url=None,
        llm_api_key=None,
        embedding_provider=None,
        embedding_model="",
        embedding_base_url=None,
        embedding_api_key=None,
        embedding_client=None,
        chat_client=None,
    ):
        if self.rag is None:
            raise RuntimeError("RAGService 未连接")

        manuscript = self.repository.get_manuscript(manuscript_id)
        if manuscript is None:
            raise KeyError(manuscript_id)

        section = next(
            (
                item for item in manuscript["sections"]
                if item["section_key"] == section_key
            ),
            None,
        )

        if section is None:
            raise KeyError(section_key)

        instructions = str(instructions or "").strip()
        if not instructions:
            raise ValueError("写作要求不能为空")

        task = str(task).upper()
        if task not in {"GENERATION", "REVISION"}:
            raise ValueError("不支持的写作任务类型")

        top_k = max(1, min(int(top_k), 50))

        query = " ".join(
            x for x in [
                manuscript["title"],
                section["title"],
                instructions,
                str(existing_text or "")[:800],
            ] if x
        )[:2000]

        retrieved = self.rag.search(
            query,
            project_id=manuscript["project_id"],
            top_k=top_k,
            mode=retrieval_mode,
            embedding_provider=embedding_provider,
            embedding_model=embedding_model,
            base_url=embedding_base_url,
            api_key=embedding_api_key,
            embedding_client=embedding_client,
        )

        results = retrieved.get("results", [])

        if not results:
            raise ValueError(
                "没有检索到可用于写作的文献证据。"
                "请先完成文献解析和 P4 索引。"
            )

        evidence_items = []
        prompt_evidence = []

        for item in results:
            citation_id = str(item.get("citation_id") or "")
            source_id = str(item.get("source_id") or "")
            chunk_id = str(item.get("id") or "")
            parse_run_id = str(item.get("parse_run_id") or "")
            literature_section_id = str(
                item.get("section_id") or ""
            )

            if not all([
                citation_id,
                source_id,
                chunk_id,
                parse_run_id,
                literature_section_id,
            ]):
                raise ValueError("P4 检索结果缺少必要的证据定位字段")

            evidence_items.append({
                "citation_id": citation_id,
                "source_id": source_id,
                "citation_key": "ref_" + source_id[:8],
                "chunk_id": chunk_id,
                "parse_run_id": parse_run_id,
                "literature_section_id": literature_section_id,
                "heading": item.get("heading", ""),
                "quote": item.get("content", ""),
                "page_start": item.get("page_start"),
                "page_end": item.get("page_end"),
                "locator": item.get("locator", {}),
            })

            prompt_evidence.append({
                "citation_id": citation_id,
                "source_title": item.get("source_title", ""),
                "doi": item.get("source_doi", ""),
                "heading": item.get("heading", ""),
                "page_start": item.get("page_start"),
                "page_end": item.get("page_end"),
                "quote": item.get("content", ""),
            })

        if chat_client is None:
            from scholar_rsi.services.rag_service import RAGService

            chat_client = RAGService._make_chat_client(
                llm_provider,
                llm_base_url,
                llm_api_key,
            )

        active_writing_prompt = self._active_writing_prompt()
        system = str(
            active_writing_prompt.get("content") or ACADEMIC_WRITING_SYSTEM_PROMPT
        )

        prompt = {
            "task": "write_manuscript_section",
            "operation": task,
            "manuscript": {
                "title": manuscript["title"],
                "document_type": manuscript["document_type"],
                "target_venue": manuscript["target_venue"],
                "language": manuscript["language"],
                "citation_style": manuscript["citation_style"],
                "profile": manuscript.get("profile", {}),
            },
            "section": {
                "key": section_key,
                "title": section["title"],
            },
            "instructions": instructions,
            "existing_text": existing_text,
            "evidence": prompt_evidence,
            "rules": [
                "不能将相关性写成因果关系。",
                "不能把单篇论文结果写成领域共识。",
                "不能编造证据中不存在的实验数据。",
                "引用只能使用输入中提供的 citation_id。",
                "修订时尽量保留已有研究事实。",
                "输出必须符合目标期刊和稿件语言。",
            ],
            "output_schema": {
                "draft": "完整章节正文，使用 [S1] 格式引用",
                "unsupported_claims": [],
                "notes": [],
            },
        }

        raw = chat_client.complete(
            system=system,
            prompt=json.dumps(prompt, ensure_ascii=False),
            model=llm_model,
        )

        payload = self._parse_response(raw)

        draft = payload.get("draft", payload.get("content", ""))

        if not isinstance(draft, str) or not draft.strip():
            raise ValueError("模型没有生成有效正文")

        allowed = {
            item["citation_id"] for item in evidence_items
        }

        mentioned = list(dict.fromkeys(
            CITATION_RE.findall(draft)
        ))

        used = [x for x in mentioned if x in allowed]
        invalid = [x for x in mentioned if x not in allowed]

        unsupported = payload.get("unsupported_claims", [])
        if not isinstance(unsupported, list):
            unsupported = [unsupported]

        notes = payload.get("notes", [])
        if not isinstance(notes, list):
            notes = [notes]

        return {
            "manuscript_id": manuscript_id,
            "section_key": section_key,
            "draft": draft.strip(),
            "evidence_items": evidence_items,
            "used_citations": used,
            "invalid_citations": invalid,
            "unsupported_claims": [
                str(x) for x in unsupported if str(x).strip()
            ],
            "notes": notes,
            "retrieval": {
                "requested_mode": retrieved.get(
                    "requested_mode", retrieval_mode
                ),
                "actual_mode": retrieved.get(
                    "actual_mode", retrieval_mode
                ),
                "warnings": retrieved.get("warnings", []),
                "result_count": retrieved.get(
                    "result_count", len(results)
                ),
            },
            "model": {
                "provider": llm_provider,
                "name": llm_model,
                "prompt_version": active_writing_prompt.get("version", PROMPT_VERSION),
            },
        }

    def export_markdown(self, manuscript_id):
        manuscript = self.repository.get_manuscript(manuscript_id)

        if manuscript is None:
            raise KeyError(manuscript_id)

        lines = [
            "# " + manuscript["title"],
            "",
        ]

        if manuscript.get("target_venue"):
            lines.extend([
                "> Target venue: " + manuscript["target_venue"],
                "",
            ])

        for section in manuscript.get("sections", []):
            lines.extend([
                "## " + section["title"],
                "",
                section.get("content", "").strip(),
                "",
            ])

        references = self.repository.list_references(manuscript_id)

        if references:
            lines.extend(["## References", ""])

            for ref in references:
                authors = []
                for author in ref.get("authors") or []:
                    if isinstance(author, dict):
                        name = (
                            author.get("literal")
                            or author.get("name")
                            or author.get("family")
                            or ""
                        )
                    else:
                        name = str(author)
                    if name:
                        authors.append(name)

                fields = [
                    ", ".join(authors),
                    ref.get("title", ""),
                    ref.get("publication", ""),
                    str(ref.get("publication_year") or ""),
                ]

                citation = ". ".join(str(x) for x in fields if x)

                doi = str(ref.get("doi") or "").strip()
                if doi:
                    citation += ". https://doi.org/" + doi.removeprefix(
                        "https://doi.org/"
                    )

                lines.append(
                    f"- [@{ref['citation_key']}] {citation}"
                )

        return "\n".join(lines).rstrip() + "\n"

    def archive_manuscript(self, manuscript_id):
        return self.repository.archive_manuscript(manuscript_id)
