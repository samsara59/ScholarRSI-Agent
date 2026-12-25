"""Application service for P3 literature intake, parsing and knowledge extraction."""

from __future__ import annotations

import base64
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
from urllib import parse, request, error

from scholar_rsi.adapters.parsers.document_parser import (
    PARSER_VERSION, ParserRegistry, TextParser,
)
from scholar_rsi.adapters.llm.literature_clients import (
    OllamaChatClient, OpenAICompatibleChatClient,
)
from scholar_rsi.storage.literature_repository import LiteratureRepository


SUPPORTED_EXTENSIONS = {
    ".pdf", ".docx", ".docm", ".tex", ".md", ".markdown", ".txt", ".bib"
}
MAX_FILE_BYTES = 200 * 1024 * 1024
from scholar_rsi.services.prompt_registry import DEFAULT_PROMPTS

KNOWLEDGE_PROMPT_VERSION = DEFAULT_PROMPTS["pdf.rule_extraction"]["version"]
PDF_RULE_EXTRACTION_SYSTEM_PROMPT = DEFAULT_PROMPTS["pdf.rule_extraction"]["content"]


class LiteratureServiceError(RuntimeError):
    pass


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _normalise_quote(value: str) -> str:
    return re.sub(r"\s+", " ", value or "").strip().casefold()


class LiteratureService:
    """Coordinates repositories, local files, parsers and optional LLM clients."""

    def __init__(self, database, project_root: str | Path):
        self.database = database
        self.project_root = Path(project_root).expanduser().resolve()
        self.repository = LiteratureRepository(database)
        self.parsers = ParserRegistry()
        self.storage_root = self.project_root / "data" / "storage" / "literature" / "assets"
        self.prompt_registry = None

    def _active_knowledge_prompt(self):
        if self.prompt_registry is not None:
            return self.prompt_registry.get_active("pdf.rule_extraction")
        return {
            "version": KNOWLEDGE_PROMPT_VERSION,
            "content": PDF_RULE_EXTRACTION_SYSTEM_PROMPT,
        }

    def import_file(
        self, file_path: str | Path, project_id: str,
        *, title: str | None = None, source_kind: str = "PAPER",
    ) -> dict:
        raw_path = Path(file_path).expanduser()
        if raw_path.is_symlink():
            raise ValueError("不允许导入符号链接文件")
        path = raw_path.resolve(strict=True)
        if not path.is_file():
            raise ValueError("导入路径不是普通文件")
        extension = path.suffix.lower()
        if extension not in SUPPORTED_EXTENSIONS:
            raise ValueError(f"不支持的文献格式：{extension or '(无扩展名)'}")
        size = path.stat().st_size
        if size <= 0:
            raise ValueError("不能导入空文件")
        if size > MAX_FILE_BYTES:
            raise ValueError(f"文件超过大小限制：{MAX_FILE_BYTES // (1024 * 1024)} MB")

        if extension == ".pdf":
            with path.open("rb") as stream:
                if not stream.read(5).startswith(b"%PDF-"):
                    raise ValueError("文件扩展名为 PDF，但文件头无效")
        elif extension in {".docx", ".docm"}:
            import zipfile
            if not zipfile.is_zipfile(path):
                raise ValueError("Word 文件不是有效的 OOXML 压缩包")

        digest = sha256_file(path)
        existing_asset = self.repository.get_asset_by_sha256(digest)
        if existing_asset:
            relative_path = existing_asset["relative_path"]
            target = self.project_root / Path(*relative_path.split("/"))
            if target.is_file() and sha256_file(target) != digest:
                raise ValueError("内容寻址存储中的文件哈希不匹配，已阻止覆盖")
            if not target.is_file():
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, target)
        else:
            relative_path = (
                Path("data") / "storage" / "literature" / "assets"
                / digest[:2] / f"{digest}{extension}"
            ).as_posix()
            target = self.project_root / Path(*relative_path.split("/"))
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.exists() and sha256_file(target) != digest:
                raise ValueError("目标存储路径已存在不同内容，拒绝覆盖")
            if not target.exists():
                with tempfile.NamedTemporaryFile(
                    prefix=".import-", suffix=".tmp", dir=target.parent, delete=False
                ) as tmp:
                    temp_path = Path(tmp.name)
                    with path.open("rb") as source:
                        shutil.copyfileobj(source, tmp, length=1024 * 1024)
                    tmp.flush()
                    os.fsync(tmp.fileno())
                try:
                    temp_path.replace(target)
                finally:
                    temp_path.unlink(missing_ok=True)

        fallback_title = not bool(title and title.strip())
        source_title = title.strip() if title and title.strip() else path.stem
        media_type = {
            ".pdf": "application/pdf",
            ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            ".docm": "application/vnd.ms-word.document.macroEnabled.12",
            ".tex": "application/x-tex",
            ".bib": "application/x-bibtex",
            ".md": "text/markdown",
            ".markdown": "text/markdown",
            ".txt": "text/plain",
        }[extension]
        path_context = " ".join(str(part).casefold() for part in path.parts)
        review_markers = ("修改意见", "批注", "导师", "review", "comments", "feedback")
        review_document_candidate = any(marker in path_context for marker in review_markers)
        record = self.repository.register_file_source(
            project_id=project_id,
            source_kind=source_kind,
            title=source_title,
            original_name=path.name,
            extension=extension,
            media_type=media_type,
            size_bytes=size,
            sha256=digest,
            relative_path=relative_path,
            metadata={
                "original_path": str(path),
                "title_is_fallback": fallback_title,
                "title_source": "USER_SUPPLIED" if not fallback_title else "FILENAME_FALLBACK",
                "title_verification_status": "NEEDS_HUMAN_CONFIRMATION",
                "document_role_candidate": (
                    "ANNOTATION_OR_REVIEW_DOCUMENT" if review_document_candidate else "UNCLASSIFIED"
                ),
                "document_role_confidence": 0.90 if review_document_candidate else 0.0,
                "target_manuscript_link_status": "UNLINKED_PENDING_HUMAN_ASSOCIATION",
                "imported_by": "ScholarRSI P3",
            },
        )
        record["copied"] = target.is_file()
        record["duplicate"] = not record.get("created", False)
        record["absolute_path"] = str(target)
        return record

    def import_doi(self, doi: str, project_id: str, timeout: int = 20) -> dict:
        doi = (doi or "").strip()
        doi = re.sub(r"^https?://(dx\.)?doi\.org/", "", doi, flags=re.I)
        doi = doi.rstrip(".,; ")
        if not re.fullmatch(r"10\.\d{4,9}/[-._;()/:A-Z0-9]+", doi, flags=re.I):
            raise ValueError("DOI 格式不正确")
        encoded = parse.quote(doi, safe="/()")
        url = "https://api.crossref.org/works/" + encoded
        req = request.Request(
            url,
            headers={
                "User-Agent": "ScholarRSI/1.0 (local research reference manager)",
                "Accept": "application/json",
            },
        )
        try:
            with request.urlopen(req, timeout=timeout) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except error.HTTPError as exc:
            raise LiteratureServiceError(f"Crossref 返回 HTTP {exc.code}") from exc
        except error.URLError as exc:
            raise LiteratureServiceError(f"无法连接 Crossref：{exc}") from exc
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise LiteratureServiceError("Crossref 返回无效数据") from exc

        item = payload.get("message") or {}
        title = (item.get("title") or [doi])[0]
        authors = [
            " ".join(x for x in (author.get("given"), author.get("family")) if x)
            for author in item.get("author", [])
        ]
        date_parts = (
            (item.get("published-print") or {}).get("date-parts")
            or (item.get("published-online") or {}).get("date-parts")
            or []
        )
        year = date_parts[0][0] if date_parts and date_parts[0] else None
        abstract = re.sub(r"<[^>]+>", " ", item.get("abstract", "") or "").strip()
        publication = (item.get("container-title") or [""])[0]
        return self.repository.create_source(
            project_id=project_id,
            source_kind="PAPER",
            title=title,
            authors=authors,
            publication=publication,
            publication_year=year,
            doi=doi,
            url=item.get("URL") or f"https://doi.org/{doi}",
            abstract=abstract,
            metadata={
                "metadata_provider": "Crossref",
                "crossref_type": item.get("type", ""),
                "publisher": item.get("publisher", ""),
                "volume": item.get("volume", ""),
                "issue": item.get("issue", ""),
                "page": item.get("page", ""),
                "issn": item.get("ISSN", []),
            },
        )

    def parse_source(self, source_id: str) -> dict:
        source = self.repository.get_source(source_id)
        if source is None:
            raise KeyError(source_id)
        asset_id = source.get("asset_id")
        if not asset_id:
            if source["source_kind"] == "CODE_REPOSITORY":
                repo = self.repository.get_code_repository(source_id)
                if not repo or not repo.get("readme_text"):
                    raise ValueError("该 GitHub 仓库没有可解析的 README")
                return self._parse_readme(source, repo["readme_text"])
            raise ValueError("该 DOI/网页来源目前只有元数据，尚未关联可解析的全文文件")

        relative_path = source.get("relative_path")
        path = self.project_root / Path(*relative_path.split("/"))
        if not path.is_file():
            raise FileNotFoundError(f"原始文献文件不存在：{path}")
        if sha256_file(path) != source["sha256"]:
            raise ValueError("原始文献 SHA256 校验失败，拒绝解析被修改的文件")

        parser = self.parsers.get(source["extension"])
        run_id = self.repository.create_parse_run(
            source_id, asset_id, parser.name, PARSER_VERSION
        )
        try:
            if isinstance(parser, TextParser):
                parsed = parser.parse(path, extension=source["extension"])
            else:
                parsed = parser.parse(path)
            if not parsed.sections:
                raise ValueError("文献解析没有提取到正文结构")
            result = self.repository.complete_parse_run(
                run_id,
                metadata=parsed.metadata,
                sections=parsed.sections,
                annotations=parsed.annotations,
                references=parsed.references,
            )
            result["parse_run_id"] = run_id
            result["parse_stats"] = {
                "sections": len(parsed.sections),
                "annotations": len(parsed.annotations),
                "references": len(parsed.references),
                "warnings": parsed.warnings,
            }
            return result
        except Exception as exc:
            self.repository.fail_parse_run(run_id, f"{type(exc).__name__}: {exc}")
            raise

    def _parse_readme(self, source: dict, readme_text: str) -> dict:
        parser = TextParser()
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".md", encoding="utf-8", delete=False
        ) as stream:
            stream.write(readme_text)
            temp_path = Path(stream.name)
        try:
            parsed = parser.parse(temp_path)
        finally:
            temp_path.unlink(missing_ok=True)
        run_id = self.repository.create_parse_run(
            source["id"], None, "github_readme", PARSER_VERSION
        )
        result = self.repository.complete_parse_run(
            run_id,
            metadata={
                "title": source["title"],
                "abstract": source.get("abstract", ""),
                "url": source.get("url", ""),
                "language": parsed.metadata.get("language", ""),
                "word_count": parsed.metadata.get("word_count", 0),
            },
            sections=parsed.sections,
            annotations=[],
            references=parsed.references,
        )
        result["parse_run_id"] = run_id
        return result

    def parse_batch(self, source_ids: list[str]) -> dict:
        completed, failed = [], []
        for source_id in source_ids:
            try:
                result = self.parse_source(source_id)
                completed.append({
                    "source_id": source_id,
                    "parse_run_id": result.get("parse_run_id"),
                    "stats": result.get("parse_stats", {}),
                })
            except Exception as exc:
                failed.append({
                    "source_id": source_id,
                    "error": f"{type(exc).__name__}: {exc}",
                })
        return {"completed": completed, "failed": failed}

    def archive_source(self, source_id: str) -> None:
        self.repository.archive_source(source_id)

    def list_sources(self, project_id: str | None) -> list[dict]:
        return self.repository.list_sources(project_id)

    def list_sections(self, source_id: str) -> list[dict]:
        return self.repository.list_sections(source_id)

    def list_annotations(self, source_id: str) -> list[dict]:
        return self.repository.list_annotations(source_id)

    def list_knowledge_items(self, project_id: str) -> list[dict]:
        return self.repository.list_knowledge_items(project_id)

    def list_knowledge_candidates(
        self, project_id: str, status: str | None = None
    ) -> list[dict]:
        return self.repository.list_knowledge_candidates(project_id, status)

    def _make_llm_client(
        self, provider: str, base_url: str | None, api_key: str | None,
    ):
        provider = provider.lower().strip()
        if provider == "codex":
            from scholar_rsi.adapters.codex import CodexClient
            return CodexClient()
        if provider == "ollama":
            return OllamaChatClient(base_url or "http://127.0.0.1:11434")
        if provider in {"openai", "openai_compatible", "api"}:
            return OpenAICompatibleChatClient(base_url=base_url, api_key=api_key)
        raise ValueError(f"不支持的模型提供方：{provider}")

    def extract_knowledge(
        self, source_id: str, *, provider: str = "codex",
        model: str = "codex", base_url: str | None = None,
        api_key: str | None = None, client=None,
    ) -> list[dict]:
        source = self.repository.get_source(source_id)
        if source is None:
            raise KeyError(source_id)
        parse_run = self.repository.latest_parse_run(source_id)
        if parse_run is None:
            raise ValueError("请先完成文献解析，再提炼知识")
        sections = self.repository.list_sections(source_id, parse_run["id"])
        if not sections:
            raise ValueError("文献没有可用于知识提炼的正文片段")

        llm = client or self._make_llm_client(provider, base_url, api_key)
        chunks = []
        current = []
        current_size = 0
        for section in sections:
            content = section["content"]
            if not content:
                continue
            # Keep the original section index so evidence can be checked later.
            for offset in range(0, len(content), 14000):
                excerpt = content[offset:offset + 14000]
                item = {
                    "section_index": section["section_index"],
                    "heading": section["heading"],
                    "section_type": section["section_type"],
                    "page_start": section["page_start"],
                    "page_end": section["page_end"],
                    "text": excerpt,
                }
                size = len(excerpt)
                if current and current_size + size > 24000:
                    chunks.append(current)
                    current, current_size = [], 0
                current.append(item)
                current_size += size
        if current:
            chunks.append(current)

        active_prompt = self._active_knowledge_prompt()
        system = str(active_prompt.get("content") or PDF_RULE_EXTRACTION_SYSTEM_PROMPT)
        active_prompt_version = str(active_prompt.get("version") or KNOWLEDGE_PROMPT_VERSION)
        extracted = []
        full_sections = {int(s["section_index"]): s for s in sections}
        for chunk_index, chunk in enumerate(chunks):
            prompt = {
                "task": "提取本批论文内容中的科研知识候选",
                "source": {
                    "title": source["title"],
                    "doi": source.get("doi", ""),
                    "publication": source.get("publication", ""),
                },
                "allowed_candidate_types": [
                    "RESEARCH_PROBLEM", "CHALLENGE", "METHOD",
                    "MECHANISM", "CONTRIBUTION", "EXPERIMENT",
                    "FINDING", "LIMITATION", "RESEARCH_RULE",
                ],
                "rules": [
                    "最多输出 8 条高价值候选；没有充分证据时返回空数组。",
                    "statement 必须忠实概括原文，不得夸大。",
                    "evidence 至少包含一条原文连续片段，quote 必须逐字复制输入。",
                    "section_index 必须使用输入中的编号。",
                    "区分作者明确陈述、实验观察和你对内容的概括。",
                    "不要输出原文没有提供的性能数值、因果关系或普遍结论。",
                ],
                "output_schema": {
                    "candidates": [{
                        "candidate_type": "METHOD",
                        "title": "简短标题",
                        "statement": "可独立理解的知识陈述",
                        "explanation": "必要的上下文和边界",
                        "confidence": 0.0,
                        "evidence": [{
                            "section_index": 0,
                            "quote": "原文连续片段",
                        }],
                    }]
                },
                "batch_index": chunk_index,
                "sections": chunk,
            }
            raw = llm.complete(
                system=system,
                prompt=json.dumps(prompt, ensure_ascii=False),
                model=model,
            )
            text = raw.strip()
            if text.startswith("```"):
                text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.I)
            try:
                payload = json.loads(text)
            except json.JSONDecodeError as exc:
                raise LiteratureServiceError(
                    f"模型第 {chunk_index + 1} 批没有返回合法 JSON：{exc}"
                ) from exc
            items = payload.get("candidates", []) if isinstance(payload, dict) else payload
            if not isinstance(items, list):
                raise LiteratureServiceError("模型 JSON 中 candidates 必须是数组")

            for item in items:
                if not isinstance(item, dict):
                    continue
                evidence_items = []
                verified_flags = []
                for evidence in item.get("evidence", []) or []:
                    if not isinstance(evidence, dict):
                        continue
                    try:
                        section_index = int(evidence.get("section_index"))
                    except (TypeError, ValueError):
                        section_index = -1
                    quote = str(evidence.get("quote") or "").strip()
                    section = full_sections.get(section_index)
                    verified = bool(
                        section and quote
                        and _normalise_quote(quote) in _normalise_quote(section["content"])
                    )
                    verified_flags.append(verified)
                    evidence_items.append({
                        "section_index": section_index,
                        "heading": section["heading"] if section else "",
                        "page_start": section["page_start"] if section else None,
                        "page_end": section["page_end"] if section else None,
                        "quote": quote,
                        "verified": verified,
                    })
                confidence = item.get("confidence", 0.0)
                try:
                    confidence = max(0.0, min(1.0, float(confidence)))
                except (TypeError, ValueError):
                    confidence = 0.0
                extracted.append({
                    "candidate_type": str(item.get("candidate_type") or "RESEARCH_NOTE").upper(),
                    "title": str(item.get("title") or "未命名知识候选").strip()[:300],
                    "statement": str(item.get("statement") or "").strip(),
                    "explanation": str(item.get("explanation") or "").strip(),
                    "confidence": confidence,
                    "evidence": evidence_items,
                    "evidence_verified": bool(evidence_items) and all(verified_flags),
                })

        deduplicated = []
        seen = set()
        for item in extracted:
            if not item["statement"] or not item["title"]:
                continue
            first_quote = (
                item["evidence"][0]["quote"] if item["evidence"] else ""
            )
            key = (
                item["candidate_type"].casefold(),
                _normalise_quote(item["statement"]),
                _normalise_quote(first_quote),
            )
            if key in seen:
                continue
            seen.add(key)
            deduplicated.append(item)

        return self.repository.create_knowledge_candidates(
            project_id=source["project_id"],
            source_id=source_id,
            parse_run_id=parse_run["id"],
            candidates=deduplicated,
            provider=provider,
            model=model,
            prompt_version=active_prompt_version,
        )

    def batch_extract_knowledge(
        self, source_ids: list[str], *, provider: str = "codex",
        model: str = "codex", base_url: str | None = None,
        api_key: str | None = None, client=None,
    ) -> dict:
        completed, failed = [], []
        for source_id in source_ids:
            try:
                candidates = self.extract_knowledge(
                    source_id, provider=provider, model=model,
                    base_url=base_url, api_key=api_key, client=client,
                )
                completed.append({"source_id": source_id, "candidate_count": len(candidates)})
            except Exception as exc:
                failed.append({"source_id": source_id, "error": f"{type(exc).__name__}: {exc}"})
        return {"completed": completed, "failed": failed}

    def review_knowledge_candidate(
        self, candidate_id: str, *, approved: bool,
        reviewed_by: str = "USER", note: str = "",
    ) -> dict:
        return self.repository.review_knowledge_candidate(
            candidate_id,
            decision="APPROVED" if approved else "REJECTED",
            reviewed_by=reviewed_by,
            note=note,
        )

    @staticmethod
    def _github_request(url: str, token: str | None = None, timeout: int = 25) -> dict:
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "ScholarRSI-LiteratureFactory/1.0",
        }
        token = token or os.getenv("GITHUB_TOKEN", "")
        if token:
            headers["Authorization"] = "Bearer " + token
        req = request.Request(url, headers=headers)
        try:
            with request.urlopen(req, timeout=timeout) as response:
                return json.loads(response.read().decode("utf-8"))
        except error.HTTPError as exc:
            body = exc.read(1500).decode("utf-8", errors="replace")
            raise LiteratureServiceError(f"GitHub API HTTP {exc.code}: {body}") from exc
        except error.URLError as exc:
            raise LiteratureServiceError(f"GitHub API 连接失败：{exc}") from exc
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise LiteratureServiceError("GitHub API 返回无效 JSON") from exc

    def sync_github_repository(
        self, repo_url: str, project_id: str, *,
        token: str | None = None, timeout: int = 25,
    ) -> dict:
        parsed = parse.urlparse((repo_url or "").strip())
        if parsed.scheme != "https" or parsed.hostname not in {"github.com", "www.github.com"}:
            raise ValueError("只接受 https://github.com/{owner}/{repo} 仓库地址")
        parts = [x for x in parsed.path.strip("/").split("/") if x]
        if len(parts) < 2:
            raise ValueError("GitHub URL 必须包含 owner/repository")
        owner, repository_name = parts[0], parts[1]
        repository_name = repository_name.removesuffix(".git")
        if not re.fullmatch(r"[A-Za-z0-9_.-]+", owner) or not re.fullmatch(r"[A-Za-z0-9_.-]+", repository_name):
            raise ValueError("GitHub owner 或 repository 名称无效")

        api_root = f"https://api.github.com/repos/{parse.quote(owner)}/{parse.quote(repository_name)}"
        metadata = self._github_request(api_root, token=token, timeout=timeout)
        readme_text = ""
        try:
            readme = self._github_request(api_root + "/readme", token=token, timeout=timeout)
            if readme.get("encoding") == "base64" and readme.get("content"):
                readme_text = base64.b64decode(readme["content"]).decode("utf-8", errors="replace")
            elif readme.get("download_url"):
                # Avoid fetching arbitrary URLs: only the official raw.githubusercontent.com host.
                download = parse.urlparse(readme["download_url"])
                if download.scheme == "https" and download.hostname == "raw.githubusercontent.com":
                    req = request.Request(
                        readme["download_url"],
                        headers={"User-Agent": "ScholarRSI-LiteratureFactory/1.0"},
                    )
                    with request.urlopen(req, timeout=timeout) as response:
                        readme_text = response.read(2 * 1024 * 1024).decode("utf-8", errors="replace")
        except LiteratureServiceError as exc:
            if "HTTP 404" not in str(exc):
                raise

        branch = metadata.get("default_branch") or "main"
        tree_payload = self._github_request(
            api_root + "/git/trees/" + parse.quote(branch, safe="") + "?recursive=1",
            token=token, timeout=timeout,
        )
        tree = tree_payload.get("tree") or []
        truncated = bool(tree_payload.get("truncated"))
        tree = [
            {
                "path": node.get("path", ""),
                "type": node.get("type", ""),
                "size": node.get("size"),
                "sha": node.get("sha", ""),
            }
            for node in tree[:5000]
            if node.get("type") in {"blob", "tree"}
        ]
        license_info = metadata.get("license") or {}
        topics = metadata.get("topics") or []
        full_name = metadata.get("full_name") or f"{owner}/{repository_name}"
        result = self.repository.upsert_code_repository(
            project_id=project_id,
            owner=owner,
            repository_name=repository_name,
            full_name=full_name,
            html_url=metadata.get("html_url") or f"https://github.com/{owner}/{repository_name}",
            description=metadata.get("description") or "",
            default_branch=branch,
            stars=int(metadata.get("stargazers_count") or 0),
            forks=int(metadata.get("forks_count") or 0),
            license_name=license_info.get("spdx_id") or license_info.get("name") or "",
            topics=topics,
            readme_text=readme_text,
            tree=tree,
            metadata={
                "github_id": metadata.get("id"),
                "language": metadata.get("language") or "",
                "created_at": metadata.get("created_at"),
                "updated_at": metadata.get("updated_at"),
                "pushed_at": metadata.get("pushed_at"),
                "open_issues": metadata.get("open_issues_count"),
                "archived": metadata.get("archived", False),
                "tree_truncated": truncated,
                "tree_entries_returned": len(tree),
            },
        )
        if readme_text.strip():
            source = self.repository.get_source(result["source_id"])
            self._parse_readme(source, readme_text)
        return result

    def list_code_repositories(self, project_id: str) -> list[dict]:
        return self.repository.list_code_repositories(project_id)
