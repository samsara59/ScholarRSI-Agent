"""P8 Mentor Critic orchestration and shared evolutionary-data facade.

The service does not self-train or silently promote model output. Critic results,
revision tasks and experience records remain reviewable, project-scoped data.
"""

from __future__ import annotations

import csv
import difflib
import hashlib
import json
import re
import unicodedata
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

from scholar_rsi.storage.critic_repository import CriticRepository
from scholar_rsi.services.prompt_registry import DEFAULT_PROMPTS
from scholar_rsi.storage.manuscript_repository import (
    ConcurrentManuscriptUpdate,
    ManuscriptRepository,
)


DEFAULT_RUBRIC = {
    "logic": "论证链条是否完整，结论是否由前文支持",
    "novelty": "创新主张是否清晰、可区分并有证据支持",
    "evidence": "关键事实、引用和实验结论是否有可追溯证据",
    "methodology": "方法描述是否完整、合理且可复现",
    "writing": "表达是否准确、连贯、符合学术写作规范",
}

CRITIC_SYSTEM_PROMPT = DEFAULT_PROMPTS["critic.system_prompt"]["content"]


class CriticService:
    def __init__(self, database, manuscript_repository=None, chat_client_factory=None):
        self.database = database
        self.repository = CriticRepository(database)
        self.manuscripts = manuscript_repository or ManuscriptRepository(database)
        self.chat_client_factory = chat_client_factory
        self.prompt_registry = None

    def _active_system_prompt(self):
        if self.prompt_registry is not None:
            return self.prompt_registry.get_active_prompt(
                "critic.system_prompt", default=CRITIC_SYSTEM_PROMPT
            )
        return CRITIC_SYSTEM_PROMPT

    @staticmethod
    def _sha256(text: str) -> str:
        return hashlib.sha256(text.encode("utf-8")).hexdigest()

    @staticmethod
    def _normalise(text: str) -> str:
        """Normalize Unicode and PDF line-wrap hyphenation for evidence checks."""
        value = unicodedata.normalize("NFKC", str(text or ""))
        value = value.replace("\u00ad", "")
        value = re.sub(
            r"(?<=[A-Za-z])-\s*(?:\r?\n\s*)?(?=[A-Za-z])",
            "",
            value
        )
        return re.sub(r"\s+", " ", value).strip().casefold()

    @staticmethod
    def _split_paragraphs(text: str) -> list[str]:
        return [item.strip() for item in re.split(r"\n\s*\n", str(text or "").strip()) if item.strip()]

    @staticmethod
    def _parse_json(content: str) -> dict:
        text = str(content or "").strip()
        if text.startswith("```"):
            text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.I)
            text = re.sub(r"\s*```$", "", text)
        try:
            value = json.loads(text)
        except json.JSONDecodeError:
            start, end = text.find("{"), text.rfind("}")
            if start < 0 or end <= start:
                raise ValueError("Critic 模型未返回有效 JSON")
            try:
                value = json.loads(text[start:end + 1])
            except json.JSONDecodeError as exc:
                raise ValueError("Critic 模型返回的 JSON 格式无效") from exc
        if not isinstance(value, dict):
            raise ValueError("Critic 输出必须是 JSON 对象")
        return value

    def _chat_client(self, provider: str, base_url: str | None, api_key: str | None,
                     project_id: str | None = None):
        if self.chat_client_factory:
            return self.chat_client_factory(provider, base_url, api_key)
        from scholar_rsi.services.rag_service import RAGService
        return RAGService._make_chat_client(provider, base_url, api_key)

    def list_manuscripts(self, project_id: str) -> list[dict]:
        return self.manuscripts.list_manuscripts(project_id) if project_id else []

    def list_annotations(self, project_id: str, manuscript_id: str | None = None,
                         status: str | None = None) -> list[dict]:
        return self.repository.list_annotations(project_id, manuscript_id=manuscript_id, status=status)

    def add_manual_annotation(self, *, project_id: str, manuscript_id: str,
                              section_key: str = "", quote: str = "", comment: str,
                              category: str = "OTHER", rationale: str = "",
                              requested_action: str = "", paragraph_index: int | None = None,
                              version_no: int = 0, source_locator: str = "") -> dict:
        annotation = self.repository.add_annotation(
            project_id=project_id, manuscript_id=manuscript_id,
            section_key=section_key, quote=quote, comment=comment,
            category=category, rationale=rationale, requested_action=requested_action,
            paragraph_index=paragraph_index, manuscript_version_no=version_no,
            source_type="HUMAN", source_locator=source_locator,
            provenance={"created_via": "P8_GUI"},
        )
        self.repository.record_experience(
            project_id=project_id, stage="P8", agent_name="MentorCritic",
            experience_type="MENTOR_ANNOTATION", title="人工导师批注",
            lesson=comment[:1000], context={"manuscript_id": manuscript_id, "section_key": section_key},
            action={"requested_action": requested_action},
            outcome={"annotation_id": annotation["id"]},
            evidence=[{"quote": quote, "source_locator": source_locator}],
            confidence=1.0, source_entity_type="mentor_annotation",
            source_entity_id=annotation["id"],
        )
        return annotation

    def _resolve_import_anchor(self, manuscript_id: str, quote: str, *,
                               preferred_section_key: str = "",
                               supplied_paragraph_index: int | None = None,
                               source_type: str = "") -> dict:
        """Resolve an imported quote to the saved manuscript without guessing.

        Source-document paragraph numbers are never copied into the manuscript
        paragraph_index. Only an exact normalized quote match can create that
        link. This matters because DOCX/PDF source pagination is not manuscript
        section paragraph numbering.
        """
        manuscript = self.manuscripts.get_manuscript(manuscript_id)
        if manuscript is None:
            raise KeyError(manuscript_id)
        quote_norm = self._normalise(quote).replace("\u00a0", " ")
        sections = manuscript.get("sections", [])
        candidates = []
        if quote_norm:
            for section in sections:
                paragraphs = self._split_paragraphs(section.get("content", ""))
                for index, paragraph in enumerate(paragraphs, 1):
                    if quote_norm in self._normalise(paragraph).replace("\u00a0", " "):
                        candidates.append((section, index, paragraph))
        if candidates:
            preferred = [x for x in candidates if x[0].get("section_key") == preferred_section_key]
            section, index, _paragraph = (preferred or candidates)[0]
            return {
                "section_key": str(section.get("section_key") or ""),
                "paragraph_index": index,
                "paragraph_locator": f"section:{section.get('section_key')}/paragraph:{index}",
                "version_no": int(section.get("current_version_no") or 0),
                "anchor_status": "EXACT_QUOTE_MATCH",
            }

        fallback = next((x for x in sections if x.get("section_key") == preferred_section_key), None)
        version = int((fallback or {}).get("current_version_no") or 0)
        # JSON/CSV paragraph_index values are user-supplied manuscript indices.
        # Do not apply them to PDF/DOCX source paragraph numbers.
        if source_type in {"JSON", "CSV"} and supplied_paragraph_index:
            paragraphs = self._split_paragraphs((fallback or {}).get("content", ""))
            if 1 <= int(supplied_paragraph_index) <= len(paragraphs):
                return {
                    "section_key": preferred_section_key,
                    "paragraph_index": int(supplied_paragraph_index),
                    "paragraph_locator": f"section:{preferred_section_key}/paragraph:{int(supplied_paragraph_index)}",
                    "version_no": version,
                    "anchor_status": "USER_SUPPLIED_PARAGRAPH_INDEX",
                }
        return {
            "section_key": preferred_section_key,
            "paragraph_index": None,
            "paragraph_locator": "",
            "version_no": version,
            "anchor_status": "NO_QUOTE" if not quote_norm else "QUOTE_NOT_FOUND_IN_MANUSCRIPT",
        }

    def import_annotation_file(self, path: str | Path, *, project_id: str,
                               manuscript_id: str, section_key: str = "",
                               version_no: int = 0, retain_path: bool = True) -> dict:
        source_path = Path(path).expanduser().resolve()
        if not source_path.is_file():
            raise FileNotFoundError(source_path)
        raw = source_path.read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        suffix = source_path.suffix.lower()
        source_type = {".json": "JSON", ".csv": "CSV", ".pdf": "PDF", ".docx": "DOCX"}.get(suffix)
        if not source_type:
            raise ValueError("批注导入仅支持 JSON、CSV、PDF、DOCX")
        if suffix == ".json":
            payload = json.loads(raw.decode("utf-8-sig"))
            records = payload.get("annotations", payload) if isinstance(payload, dict) else payload
            if not isinstance(records, list):
                raise ValueError("JSON 文件必须是批注数组或包含 annotations 数组")
        elif suffix == ".csv":
            import io
            records = list(csv.DictReader(io.StringIO(raw.decode("utf-8-sig"))))
        elif suffix == ".pdf":
            records = self._extract_pdf_annotations(source_path)
        else:
            records = self._extract_docx_comments(source_path)
        if not records:
            raise ValueError("文件中没有识别到带有批注正文的记录；纯高亮不作为导师意见导入")

        imported, duplicates = [], []
        skipped_empty = 0
        for index, record in enumerate(records, 1):
            if not isinstance(record, dict):
                continue
            comment = str(record.get("comment") or record.get("text") or record.get("contents") or record.get("annotation") or "").strip()
            if not comment:
                skipped_empty += 1
                continue
            quote = str(record.get("quote") or record.get("selected_text") or record.get("highlighted_text") or "").strip()
            local_section = str(record.get("section_key") or section_key or "")
            supplied_index = self._optional_int(record.get("paragraph_index"))
            anchor = self._resolve_import_anchor(
                manuscript_id, quote, preferred_section_key=local_section,
                supplied_paragraph_index=supplied_index, source_type=source_type,
            )
            locator = str(
                record.get("source_locator") or record.get("location") or record.get("page")
                or f"record:{index}"
            )
            # Source locator must distinguish multiple comments on the same page.
            if locator in {"", "None"}:
                locator = f"record:{index}"
            record_provenance = record.get("provenance") if isinstance(record.get("provenance"), dict) else {}
            provenance = {
                **record_provenance,
                "intake_version": "MENTOR_DOCUMENT_INTAKE_V1",
                "source_file": source_path.name,
                "source_path": str(source_path) if retain_path else "",
                "source_sha256": digest,
                "source_type": source_type,
                "record_index": index,
                "extraction_method": str(record.get("extraction_method") or f"{source_type}_ANNOTATION"),
                "anchor_status": anchor["anchor_status"],
                "author": str(record.get("author") or record_provenance.get("author") or ""),
                "source_created_at": str(record.get("source_created_at") or record_provenance.get("source_created_at") or ""),
                "source_modified_at": str(record.get("source_modified_at") or record_provenance.get("source_modified_at") or ""),
            }
            for key in (
                "page_number", "annotation_id", "annotation_subtype", "annotation_subject", "annotation_initials",
                "pdf_rect", "pdf_vertices", "docx_comment_id", "source_paragraph_index",
                "source_paragraph_end", "source_paragraph_count", "quote_extraction_status",
            ):
                if record.get(key) not in (None, ""):
                    provenance[key] = record.get(key)
            # Idempotency: the same physical source comment cannot be duplicated
            # by importing the same file again for the same manuscript.
            with self.database.read() as conn:
                existing = conn.execute(
                    """SELECT id FROM mentor_annotations
                       WHERE project_id=? AND manuscript_id=? AND source_sha256=?
                         AND source_locator=? AND comment=? LIMIT 1""",
                    (project_id, manuscript_id, digest, locator, comment),
                ).fetchone()
            if existing is not None:
                duplicates.append(str(existing["id"]))
                continue
            record_version = self._optional_int(record.get("version_no"))
            resolved_version = int(record_version if record_version is not None else (version_no or anchor["version_no"]))
            annotation = self.repository.add_annotation(
                project_id=project_id, manuscript_id=manuscript_id,
                section_key=anchor["section_key"] or local_section,
                paragraph_index=anchor["paragraph_index"],
                paragraph_locator=anchor["paragraph_locator"],
                manuscript_version_no=resolved_version,
                source_type=source_type, source_name=source_path.name,
                source_sha256=digest, source_locator=locator,
                quote=quote, comment=comment,
                category=str(record.get("category") or record.get("subject") or "OTHER"),
                rationale=str(record.get("rationale") or ""),
                requested_action=str(record.get("requested_action") or record.get("action") or ""),
                status="PENDING",
                provenance=provenance,
            )
            imported.append(annotation)

        if not imported and not duplicates:
            raise ValueError("未找到包含有效批注内容的记录")
        if imported:
            self.repository.record_experience(
                project_id=project_id, stage="P8", agent_name="AnnotationImporter",
                experience_type="ANNOTATION_IMPORT", title=f"导入 {len(imported)} 条待核验批注",
                lesson=f"从 {source_path.name} 导入 {len(imported)} 条待核验批注；未自动确认为导师金标准。",
                context={"manuscript_id": manuscript_id, "section_key": section_key},
                outcome={"imported_count": len(imported), "duplicate_count": len(duplicates), "source_sha256": digest},
                evidence=[{"source_name": source_path.name, "source_sha256": digest}],
                confidence=1.0, source_entity_type="annotation_import", source_entity_id=digest,
            )
        return {
            "source_name": source_path.name, "source_path": str(source_path) if retain_path else "",
            "source_sha256": digest, "source_type": source_type,
            "record_count": len(records), "imported_count": len(imported),
            "duplicate_count": len(duplicates), "skipped_empty_count": skipped_empty,
            "pending_confirmation": True, "annotations": imported,
            "duplicate_annotation_ids": duplicates,
        }

    def import_annotation_files(self, paths, *, project_id: str, manuscript_id: str,
                                section_key: str = "", version_no: int = 0) -> dict:
        """Import multiple source documents for one selected manuscript.

        Each annotation is stored as PENDING. This method never confirms
        authorship, starts P9/P10, or copies P3 queue entries into mentor gold.
        """
        unique_paths = []
        seen = set()
        for value in paths or []:
            path = Path(value).expanduser().resolve()
            key = str(path).casefold()
            if key not in seen:
                seen.add(key)
                unique_paths.append(path)
        if not unique_paths:
            raise ValueError("没有选择 PDF/DOCX 来源文件")
        results, errors = [], []
        for path in unique_paths:
            try:
                results.append(self.import_annotation_file(
                    path, project_id=project_id, manuscript_id=manuscript_id,
                    section_key=section_key, version_no=version_no,
                ))
            except Exception as exc:
                errors.append({"source_name": path.name, "source_path": str(path),
                               "error": f"{type(exc).__name__}: {exc}"})
        return {
            "project_id": project_id, "manuscript_id": manuscript_id,
            "files_selected": len(unique_paths), "files_processed": len(results),
            "files_failed": len(errors),
            "imported_count": sum(int(item.get("imported_count", 0)) for item in results),
            "duplicate_count": sum(int(item.get("duplicate_count", 0)) for item in results),
            "pending_confirmation": True, "training_started": False,
            "sources": results, "errors": errors,
        }

    @staticmethod
    def _optional_int(value):
        try:
            return int(value) if value not in (None, "") else None
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _extract_pdf_annotations(path: Path) -> list[dict]:
        """Extract PDF comments with author/date/geometry and highlighted text.

        PyMuPDF is preferred because it can recover the text inside highlight
        geometry. pypdf remains a fallback for environments without PyMuPDF.
        """
        records = []
        fitz_error = ""
        try:
            try:
                import pymupdf as fitz
            except ImportError:
                import fitz
            document = fitz.open(str(path))
            try:
                for page_number, page in enumerate(document, 1):
                    for annotation_index, annotation in enumerate(page.annots() or [], 1):
                        info = annotation.info or {}
                        comment = str(info.get("content") or "").strip()
                        if not comment:
                            continue
                        vertices = list(annotation.vertices or [])
                        quote_parts = []
                        if vertices and len(vertices) % 4 == 0:
                            for offset in range(0, len(vertices), 4):
                                try:
                                    quad = fitz.Quad(*vertices[offset:offset + 4])
                                    part = str(page.get_textbox(quad.rect) or "").strip()
                                except Exception:
                                    part = ""
                                if part and part not in quote_parts:
                                    quote_parts.append(part)
                        if not quote_parts:
                            try:
                                part = str(page.get_textbox(annotation.rect) or "").strip()
                            except Exception:
                                part = ""
                            if part:
                                quote_parts.append(part)
                        quote = " ".join(quote_parts).strip()
                        annotation_id = str(info.get("id") or f"page{page_number}-annotation{annotation_index}")
                        subtype = ""
                        try:
                            subtype = str(annotation.type[1])
                        except Exception:
                            pass
                        locator = f"PDF page {page_number} annotation {annotation_id}"
                        if subtype in ("FreeText","Text"):
                            quote = ""
                        records.append({
                            "comment": comment, "quote": quote,
                            "category": str(info.get("subject") or subtype or "PDF_ANNOTATION"),
                            "source_locator": locator, "location": locator, "page_number": page_number,
                            "author": str(info.get("title") or ""),
                            "source_created_at": str(info.get("creationDate") or ""),
                            "source_modified_at": str(info.get("modDate") or ""),
                            "annotation_id": annotation_id,
                            "annotation_subtype": subtype,
                            "annotation_subject": str(info.get("subject") or ""),
                            "pdf_rect": [float(x) for x in annotation.rect],
                            "pdf_vertices": [[float(v[0]), float(v[1])] for v in vertices],
                            "quote_extraction_status": "EXTRACTED_FROM_ANNOTATION_GEOMETRY" if quote else "NO_TEXT_IN_ANNOTATION_GEOMETRY",
                            "extraction_method": "PYMUPDF_ANNOTATION_GEOMETRY_V1",
                        })
            finally:
                document.close()
            if records:
                return records
        except ImportError:
            pass
        except Exception as exc:
            # A malformed/unsupported PDF can still be inspected through pypdf.
            fitz_error = f"{type(exc).__name__}: {exc}"
        else:
            fitz_error = ""
        try:
            from pypdf import PdfReader
        except ImportError as exc:
            raise RuntimeError("PDF 批注解析需要安装 PyMuPDF 或 pypdf") from exc
        reader = PdfReader(str(path), strict=False)
        for page_number, page in enumerate(reader.pages, 1):
            for annotation_index, annotation_ref in enumerate(page.get("/Annots", []) or [], 1):
                annotation = annotation_ref.get_object()
                comment = str(annotation.get("/Contents") or "").strip()
                if not comment:
                    continue
                annotation_id = str(annotation.get("/NM") or f"page{page_number}-annotation{annotation_index}")
                locator = f"PDF page {page_number} annotation {annotation_id}"
                rect = annotation.get("/Rect")
                vertices = annotation.get("/QuadPoints")
                records.append({
                    "comment": comment, "quote": "",
                    "category": str(annotation.get("/Subj") or annotation.get("/Subtype") or "PDF_ANNOTATION"),
                    "source_locator": locator, "location": locator, "page_number": page_number,
                    "author": str(annotation.get("/T") or ""),
                    "source_created_at": str(annotation.get("/CreationDate") or ""),
                    "source_modified_at": str(annotation.get("/M") or ""),
                    "annotation_id": annotation_id,
                    "annotation_subtype": str(annotation.get("/Subtype") or ""),
                    "annotation_subject": str(annotation.get("/Subj") or ""),
                    "pdf_rect": list(rect) if rect is not None else [],
                    "pdf_vertices": list(vertices) if vertices is not None else [],
                    "quote_extraction_status": "NOT_AVAILABLE_WITH_PYPDF_FALLBACK",
                    "extraction_method": "PYPDF_ANNOTATION_METADATA_FALLBACK_V1",
                    "provenance": {"fitz_error": fitz_error} if fitz_error else {},
                })
        return records

    @staticmethod
    def _extract_docx_comments(path: Path) -> list[dict]:
        """Extract Word comments and their anchored text range, author and date."""
        namespace = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
        w_ns = "{" + namespace["w"] + "}"
        with zipfile.ZipFile(path, "r") as archive:
            names = set(archive.namelist())
            if "word/comments.xml" not in names or "word/document.xml" not in names:
                return []
            if sum(archive.getinfo(n).file_size for n in ("word/comments.xml", "word/document.xml")) > 64*1024**2:
                raise ValueError("Word 文件解压后的正文和批注过大，请分章导入")
            comments_root = ET.fromstring(archive.read("word/comments.xml"))
            document_root = ET.fromstring(archive.read("word/document.xml"))
        comments = {}
        for node in comments_root.findall(".//w:comment", namespace):
            comment_id = node.attrib.get(w_ns + "id", "")
            text_parts = []
            for child in node.iter():
                if child.tag == w_ns + "t":
                    text_parts.append(child.text or "")
                elif child.tag == w_ns + "tab":
                    text_parts.append("\t")
                elif child.tag == w_ns + "br":
                    text_parts.append("\n")
            text = "".join(text_parts).strip()
            if comment_id and text:
                comments[comment_id] = {
                    "comment": text,
                    "author": str(node.attrib.get(w_ns + "author", "")),
                    "date": str(node.attrib.get(w_ns + "date", "")),
                    "initials": str(node.attrib.get(w_ns + "initials", "")),
                }

        paragraphs = document_root.findall(".//w:body//w:p", namespace)
        active_comment_ids: set[str] = set()
        quote_parts: dict[str, list[str]] = {key: [] for key in comments}
        paragraph_ids: dict[str, set[int]] = {key: set() for key in comments}
        for paragraph_index, paragraph in enumerate(paragraphs, 1):
            paragraph_text_parts = []
            for node in paragraph.iter():
                if node.tag == w_ns + "commentRangeStart":
                    comment_id = str(node.attrib.get(w_ns + "id", ""))
                    if comment_id in comments:
                        active_comment_ids.add(comment_id)
                elif node.tag == w_ns + "commentRangeEnd":
                    comment_id = str(node.attrib.get(w_ns + "id", ""))
                    active_comment_ids.discard(comment_id)
                elif node.tag == w_ns + "t":
                    value = node.text or ""
                    paragraph_text_parts.append(value)
                    for comment_id in active_comment_ids:
                        quote_parts[comment_id].append(value)
                        paragraph_ids[comment_id].add(paragraph_index)
                elif node.tag == w_ns + "tab":
                    paragraph_text_parts.append("\t")
                    for comment_id in active_comment_ids:
                        quote_parts[comment_id].append("\t")
                        paragraph_ids[comment_id].add(paragraph_index)
                elif node.tag == w_ns + "br":
                    paragraph_text_parts.append("\n")
                    for comment_id in active_comment_ids:
                        quote_parts[comment_id].append("\n")
                        paragraph_ids[comment_id].add(paragraph_index)
            paragraph_text = "".join(paragraph_text_parts).strip()
            # Some legacy Word files contain commentReference but no range markers.
            referenced = {
                str(marker.attrib.get(w_ns + "id", ""))
                for marker in paragraph.findall(".//w:commentReference", namespace)
            }
            for comment_id in referenced:
                if comment_id in comments and not "".join(quote_parts[comment_id]).strip() and paragraph_text:
                    quote_parts[comment_id].append(paragraph_text)
                    paragraph_ids[comment_id].add(paragraph_index)

        records = []
        for comment_id, metadata in comments.items():
            indexes = sorted(paragraph_ids.get(comment_id, set()))
            if not indexes:
                continue
            quote = "".join(quote_parts.get(comment_id, [])).strip()
            start_index, end_index = indexes[0], indexes[-1]
            locator = (
                f"DOCX paragraphs {start_index}-{end_index} comment {comment_id}"
                if start_index != end_index else f"DOCX paragraph {start_index} comment {comment_id}"
            )
            records.append({
                "comment": metadata["comment"], "quote": quote,
                "category": "DOCX_COMMENT", "source_locator": locator,
                "location": locator, "author": metadata["author"],
                "source_created_at": metadata["date"],
                "annotation_initials": metadata["initials"],
                "docx_comment_id": comment_id,
                "source_paragraph_index": start_index,
                "source_paragraph_end": end_index,
                "source_paragraph_count": len(indexes),
                "quote_extraction_status": "EXTRACTED_FROM_COMMENT_RANGE" if quote else "NO_COMMENT_RANGE_TEXT",
                "extraction_method": "DOCX_COMMENT_RANGE_V1",
            })
        return records

    def critique_section(self, manuscript_id: str, section_key: str, *,
                         provider: str = "codex", model: str = "codex",
                         base_url: str | None = None, api_key: str | None = None,
                         chat_client=None, rubric: dict | None = None,
                         max_paragraphs: int = 40) -> dict:
        manuscript = self.manuscripts.get_manuscript(manuscript_id)
        if manuscript is None:
            raise KeyError(manuscript_id)
        project_id = manuscript["project_id"]
        section = next((item for item in manuscript["sections"] if item["section_key"] == section_key), None)
        if section is None:
            raise KeyError(section_key)
        paragraphs = self._split_paragraphs(section.get("content", ""))
        if not paragraphs:
            raise ValueError("当前章节没有已保存的正文，无法进行段落级批判")
        if len(paragraphs) > max_paragraphs:
            paragraphs = paragraphs[:max_paragraphs]
        input_payload = {
            "manuscript_title": manuscript["title"],
            "target_venue": manuscript.get("target_venue", ""),
            "section_key": section_key,
            "section_title": section.get("title", section_key),
            "version_no": int(section.get("current_version_no", 0)),
            "rubric": rubric or DEFAULT_RUBRIC,
            "paragraphs": [{"paragraph_index": i, "text": value} for i, value in enumerate(paragraphs, 1)],
        }
        input_text = json.dumps(input_payload, ensure_ascii=False, indent=2)
        input_hash = self._sha256(input_text)
        started = self._now()
        client = chat_client or self._chat_client(provider, base_url, api_key, project_id=project_id)
        prompt = (
            "请对以下论文段落进行严格的科研导师评审。逐段指出可验证的问题，引用必须来自对应段落。"
            "不要将推测写成事实；证据不足时明确指出证据缺口。评分维度遵循 rubric。\n\n"
            + input_text
        )
        try:
            raw = client.complete(system=self._active_system_prompt(), prompt=prompt, model=model)
            parsed = self._parse_json(raw)
            score = self._score_value(parsed.get("overall_score", parsed.get("score")))
            dimensions = self._normalise_dimensions(parsed.get("dimensions") or {})
            findings = self._ground_findings(parsed.get("findings") or [], paragraphs)
            review = self.repository.create_review(
                project_id=project_id, manuscript_id=manuscript_id,
                section_id=section["id"], section_key=section_key,
                version_no=int(section.get("current_version_no", 0)),
                provider=provider, model=model, input_sha256=input_hash,
                overall_score=score, summary=str(parsed.get("summary") or ""),
                dimensions=dimensions, findings=findings,
            )
            for finding in review["findings"]:
                if finding["grounding_status"] != "GROUNDED":
                    continue
                self.repository.create_revision_task(
                    project_id=project_id, manuscript_id=manuscript_id,
                    section_id=section["id"], section_key=section_key,
                    title=f"[{finding['severity']}] {finding['category']}：{finding['quote'][:48]}",
                    description=(finding["rationale"] + "\n修改建议：" + finding["recommendation"]).strip(),
                    priority=finding["severity"], finding_id=finding["id"],
                    source_version_no=int(section.get("current_version_no", 0)),
                    status="PROPOSED",
                )
            output_hash = self._sha256(str(raw))
            self.repository.record_trace(
                project_id=project_id, stage="P8", agent_name="MentorCritic",
                provider=provider, model=model, input_sha256=input_hash,
                output_sha256=output_hash, status="COMPLETED", started_at=started,
                completed_at=self._now(), metrics={
                    "paragraph_count": len(paragraphs), "finding_count": len(findings),
                    "grounded_count": sum(1 for item in findings if item["grounding_status"] == "GROUNDED"),
                    "overall_score": score,
                },
            )
            self.repository.record_experience(
                project_id=project_id, stage="P8", agent_name="MentorCritic",
                experience_type="CRITIC_REVIEW", title=f"稿件批判：{manuscript['title']} / {section_key}",
                lesson=str(parsed.get("summary") or "已完成段落级批判。"),
                context={"manuscript_id": manuscript_id, "section_key": section_key,
                         "version_no": input_payload["version_no"]},
                action={"provider": provider, "model": model, "rubric": rubric or DEFAULT_RUBRIC},
                outcome={"review_id": review["id"], "score": score,
                         "grounded_findings": sum(1 for item in findings if item["grounding_status"] == "GROUNDED")},
                evidence=[{"input_sha256": input_hash, "review_id": review["id"]}],
                confidence=0.8, source_entity_type="critic_review", source_entity_id=review["id"],
            )
            return review
        except Exception as exc:
            self.repository.record_trace(
                project_id=project_id, stage="P8", agent_name="MentorCritic",
                provider=provider, model=model, input_sha256=input_hash,
                status="FAILED", started_at=started, completed_at=self._now(),
                error={"type": type(exc).__name__, "message": str(exc)},
            )
            raise

    @staticmethod
    def _now():
        from datetime import datetime, timezone
        return datetime.now(timezone.utc).isoformat()

    @staticmethod
    def _score_value(value):
        if value is None:
            return None
        score = float(value)
        if not 0 <= score <= 100:
            raise ValueError("Critic 总评分超出 0-100 范围")
        return score

    @staticmethod
    def _normalise_dimensions(value: dict) -> dict:
        result = {}
        for key in DEFAULT_RUBRIC:
            score = value.get(key)
            if score is not None:
                score = float(score)
                if not 0 <= score <= 100:
                    raise ValueError(f"评分维度 {key} 超出 0-100 范围")
            result[key] = score
        return result

    def _ground_findings(self, raw_findings: list, paragraphs: list[str]) -> list[dict]:
        if not isinstance(raw_findings, list):
            raise ValueError("Critic findings 必须是数组")
        result = []
        categories = {"LOGIC", "NOVELTY", "EVIDENCE", "METHODOLOGY", "WRITING", "CITATION", "FIGURE", "OTHER"}
        severities = {"LOW", "MEDIUM", "HIGH", "CRITICAL"}
        for raw in raw_findings[:200]:
            if not isinstance(raw, dict):
                continue
            quote = str(raw.get("quote") or "").strip()
            paragraph_index = self._optional_int(raw.get("paragraph_index"))
            paragraph = paragraphs[paragraph_index - 1] if paragraph_index and 1 <= paragraph_index <= len(paragraphs) else ""

            target = self._normalise(quote)
            grounded = bool(
                target and paragraph and target in self._normalise(paragraph)
            )

            # If the supplied index is incorrect, recover only when exactly
            # one paragraph contains the normalized source quote.
            if target and not grounded:
                candidate_matches = [
                    (index, candidate)
                    for index, candidate in enumerate(paragraphs, 1)
                    if target in self._normalise(candidate)
                ]

                if len(candidate_matches) == 1:
                    paragraph_index, paragraph = candidate_matches[0]
                    grounded = True
            category = str(raw.get("category") or "OTHER").upper()
            severity = str(raw.get("severity") or "MEDIUM").upper()
            confidence = float(raw.get("confidence", 0.0) or 0.0)
            if not 0 <= confidence <= 1:
                raise ValueError("Critic finding confidence 必须在 0 到 1 之间")
            result.append({
                "id": __import__("uuid").uuid4().hex,
                "paragraph_index": paragraph_index or 0,
                "paragraph_text": paragraph,
                "quote": quote,
                "category": category if category in categories else "OTHER",
                "severity": severity if severity in severities else "MEDIUM",
                "rationale": str(raw.get("rationale") or ""),
                "recommendation": str(raw.get("recommendation") or raw.get("action") or ""),
                "evidence": raw.get("evidence") if isinstance(raw.get("evidence"), list) else [],
                "confidence": confidence,
                "grounding_status": "GROUNDED" if grounded else "FAILED",
            })
        return result

    def approve_review(self, review_id: str, *, reviewer_note: str = "") -> dict:
        review = self.repository.review_status(review_id, "APPROVED", reviewer_note)
        with self.database.read() as conn:
            experience_ids = [row[0] for row in conn.execute(
                "SELECT id FROM experience_records WHERE source_entity_type='critic_review' AND source_entity_id=?",
                (review_id,),
            ).fetchall()]
        for experience_id in experience_ids:
            self.repository.review_experience(
                experience_id, status="APPROVED", reviewer="human-reviewer", share_globally=False,
            )
        return review

    def reject_review(self, review_id: str, *, reviewer_note: str = "") -> dict:
        review = self.repository.review_status(review_id, "REJECTED", reviewer_note)
        with self.database.read() as conn:
            experience_ids = [row[0] for row in conn.execute(
                "SELECT id FROM experience_records WHERE source_entity_type='critic_review' AND source_entity_id=?",
                (review_id,),
            ).fetchall()]
        for experience_id in experience_ids:
            self.repository.review_experience(
                experience_id, status="REJECTED", reviewer="human-reviewer", share_globally=False,
            )
        return review

    def create_revision_task_from_annotation(self, annotation_id: str) -> dict:
        annotation = self.repository.get_annotation(annotation_id)
        if annotation is None:
            raise KeyError(annotation_id)
        if not annotation.get("section_key"):
            raise ValueError("该批注尚未绑定稿件章节，无法生成可执行修订任务")
        manuscript = self.manuscripts.get_manuscript(annotation["manuscript_id"])
        section = next((item for item in manuscript["sections"]
                        if item["section_key"] == annotation["section_key"]), None)
        if section is None:
            raise ValueError("批注对应的章节已不存在")
        task = self.repository.create_revision_task(
            project_id=annotation["project_id"], manuscript_id=annotation["manuscript_id"],
            section_id=section["id"], section_key=annotation["section_key"],
            title=f"[导师批注] {annotation['comment'][:64]}",
            description=(annotation.get("rationale", "") + "\n修改要求：" +
                         (annotation.get("requested_action") or annotation["comment"])).strip(),
            priority="HIGH" if annotation["category"] in {"EVIDENCE", "LOGIC", "METHODOLOGY", "NOVELTY"} else "MEDIUM",
            annotation_id=annotation_id,
            source_version_no=int(annotation.get("manuscript_version_no") or section.get("current_version_no", 0)),
            status="PROPOSED",
        )
        self.repository.record_experience(
            project_id=annotation["project_id"], stage="P8", agent_name="RevisionWorkflow",
            experience_type="ANNOTATION_TO_TASK", title=task["title"],
            lesson="导师批注已转换为可追踪的修订任务。",
            context={"manuscript_id": annotation["manuscript_id"], "section_key": annotation["section_key"]},
            action={"annotation_id": annotation_id, "task_id": task["id"]},
            outcome={"task_status": task["status"]},
            evidence=[{"annotation_id": annotation_id, "source_sha256": annotation["source_sha256"]}],
            confidence=1.0, source_entity_type="revision_task", source_entity_id=task["id"],
        )
        return task

    def list_revision_tasks(self, project_id: str, manuscript_id: str | None = None,
                            status: str | None = None) -> list[dict]:
        return self.repository.list_revision_tasks(project_id, manuscript_id=manuscript_id, status=status)

    def update_revision_task(self, task_id: str, *, status: str,
                             resolution_note: str = "") -> dict:
        return self.repository.update_revision_task(task_id, status=status, resolution_note=resolution_note)

    def resolve_revision_task(self, task_id: str, *, resolution_note: str,
                               revised_content: str,
                               expected_section_version_no: int | None = None,
                               evidence_items: list[dict] | None = None) -> dict:
        task = self.repository.get_revision_task(task_id)
        if task is None:
            raise KeyError(task_id)
        if task["status"] == "RESOLVED":
            with self.database.read() as conn:
                example_row = conn.execute(
                    "SELECT * FROM feedback_dataset_examples "
                    "WHERE source_type='REVISION_TASK' AND source_record_id=?",
                    (task_id,),
                ).fetchone()
            example = None
            if example_row:
                example = dict(example_row)
                example["label"] = json.loads(example.pop("label_json") or "{}")
                example["provenance"] = json.loads(example.pop("provenance_json") or "{}")
            return {
                "task": task,
                "saved_version": {
                    "section_version_no": int(task.get("target_version_no") or 0),
                    "content_sha256": task.get("revised_content_sha256") or "",
                    "idempotent_reuse": True,
                },
                "feedback_example": example,
                "idempotent_reuse": True,
            }
        if task["status"] in {"REJECTED"}:
            raise ValueError("已拒绝的修订任务不能完成")
        revised_content = str(revised_content or "")
        if not revised_content.strip():
            raise ValueError("修订后的正文不能为空")
        evidence_items = list(evidence_items or [])
        allowed_citation_ids = {
            str(item.get("citation_id") or "").strip()
            for item in evidence_items
            if str(item.get("citation_id") or "").strip()
        }
        cited_ids = set(re.findall(r"\[(S\d+)\]", revised_content))
        unmapped_ids = sorted(cited_ids - allowed_citation_ids)
        if unmapped_ids or "[UNVERIFIED_CITATION]" in revised_content:
            raise ValueError(
                "修订正文包含未映射或未核验的引用标记："
                + ", ".join(unmapped_ids or ["UNVERIFIED_CITATION"])
            )
        manuscript = self.manuscripts.get_manuscript(task["manuscript_id"])
        if manuscript is None or manuscript["project_id"] != task["project_id"]:
            raise ValueError("修订任务关联稿件不存在或项目不匹配")
        section = next((item for item in manuscript["sections"] if item["section_key"] == task["section_key"]), None)
        if section is None:
            raise KeyError(task["section_key"])
        current_section_version = int(section["current_version_no"])
        if (expected_section_version_no is not None
                and current_section_version != int(expected_section_version_no)):
            raise ConcurrentManuscriptUpdate(
                "修订草稿生成后，章节已被其他操作更新："
                f"当前 V{current_section_version}，草稿基于 "
                f"V{int(expected_section_version_no)}。请重新生成或人工合并。"
            )
        digest = self._sha256(revised_content)
        if section.get("content", "") == revised_content:
            # A retry after a partial failure must not append an identical version.
            saved = {"section_version_no": int(section["current_version_no"]),
                     "content_sha256": digest, "idempotent_reuse": True}
        else:
            saved = self.manuscripts.save_section_version(
                manuscript_id=task["manuscript_id"], section_key=task["section_key"],
                content=revised_content, expected_version=int(section["current_version_no"]),
                source_type="HUMAN_REVISION", change_reason=f"P8 修订任务：{task['title']}",
                evidence_items=evidence_items,
            )
        source_text = task["description"]
        if task.get("finding_id"):
            with self.database.read() as conn:
                finding = conn.execute("SELECT quote,paragraph_text FROM critic_findings WHERE id=?", (task["finding_id"],)).fetchone()
            if finding:
                source_text = (finding["quote"] or finding["paragraph_text"] or "") + "\n" + source_text
        elif task.get("annotation_id"):
            with self.database.read() as conn:
                annotation = conn.execute("SELECT quote,comment FROM mentor_annotations WHERE id=?", (task["annotation_id"],)).fetchone()
            if annotation:
                source_text = (annotation["quote"] or "") + "\n" + annotation["comment"]
        example = self.repository.add_feedback_example(
            project_id=task["project_id"], manuscript_id=task["manuscript_id"],
            source_type="REVISION_TASK", source_record_id=task_id,
            section_key=task["section_key"], input_text=source_text.strip() or task["title"],
            target_text=revised_content,
            label={"priority": task["priority"], "resolution_note": resolution_note,
                    "source_version_no": task["source_version_no"],
                    "target_version_no": saved["section_version_no"]},
            provenance={"task_id": task_id, "manuscript_id": task["manuscript_id"],
                        "section_key": task["section_key"], "revision_sha256": digest},
        )
        updated = self.repository.update_revision_task(
            task_id, status="RESOLVED", resolution_note=resolution_note,
            target_version_no=saved["section_version_no"], revised_content_sha256=digest,
        )
        self.repository.record_experience(
            project_id=task["project_id"], stage="P8", agent_name="RevisionWorkflow",
            experience_type="REVISION_OUTCOME", title=task["title"],
            lesson=resolution_note or "修订任务已完成。",
            context={"manuscript_id": task["manuscript_id"], "section_key": task["section_key"]},
            action={"task_id": task_id},
            outcome={"status": "RESOLVED", "target_version_no": saved["section_version_no"]},
            evidence=[{"feedback_example_id": example["id"], "revision_sha256": digest}],
            confidence=1.0, quality_status="APPROVED", sharing_scope="PROJECT_ONLY",
            source_entity_type="revision_task", source_entity_id=task_id,
        )
        return {"task": updated, "saved_version": saved, "feedback_example": example}

    def compare_section_versions(self, manuscript_id: str, section_key: str,
                                 version_a: int, version_b: int) -> dict:
        manuscript = self.manuscripts.get_manuscript(manuscript_id)
        if manuscript is None:
            raise KeyError(manuscript_id)
        section = next((item for item in manuscript["sections"] if item["section_key"] == section_key), None)
        if section is None:
            raise KeyError(section_key)
        versions = self.manuscripts.list_section_versions(manuscript_id, section["id"])
        by_number = {int(item["version_no"]): item for item in versions}
        if int(version_a) not in by_number or int(version_b) not in by_number:
            raise KeyError(f"章节版本不存在：V{version_a} 或 V{version_b}")
        left, right = by_number[int(version_a)]["content"], by_number[int(version_b)]["content"]
        diff = "\n".join(difflib.unified_diff(
            left.splitlines(), right.splitlines(),
            fromfile=f"V{version_a}", tofile=f"V{version_b}", lineterm="",
        ))
        return {
            "manuscript_id": manuscript_id, "section_key": section_key,
            "version_a": int(version_a), "version_b": int(version_b),
            "similarity": difflib.SequenceMatcher(None, left, right).ratio(),
            "added_lines": max(0, len(right.splitlines()) - len(left.splitlines())),
            "removed_lines": max(0, len(left.splitlines()) - len(right.splitlines())),
            "diff": diff,
        }

    def score_manuscript_version(self, manuscript_id: str, version_no: int, *,
                                 provider: str = "codex", model: str = "codex",
                                 base_url: str | None = None, api_key: str | None = None,
                                 chat_client=None, rubric: dict | None = None) -> dict:
        manuscript = self.manuscripts.get_manuscript(manuscript_id)
        if manuscript is None:
            raise KeyError(manuscript_id)
        project_id = manuscript["project_id"]
        versions = self.manuscripts.list_manuscript_versions(manuscript_id)
        selected = next((item for item in versions if int(item["version_no"]) == int(version_no)), None)
        if selected is None:
            raise KeyError(f"稿件版本不存在：V{version_no}")
        snapshot = selected.get("snapshot") or {}
        sections = snapshot.get("sections") or []
        if not sections:
            raise ValueError("该稿件版本没有可评分的章节内容")
        content = "\n\n".join(
            f"## {item.get('title') or item.get('section_key') or 'Section'}\n{item.get('content') or ''}"
            for item in sections
        ).strip()
        if not content:
            raise ValueError("该稿件版本正文为空")
        input_hash = self._sha256(content)
        client = chat_client or self._chat_client(provider, base_url, api_key, project_id=project_id)
        prompt = (
            "请对整篇稿件版本进行历史质量评分。只根据正文，不得虚构证据。"
            "请按逻辑、创新性、证据、方法、写作五个维度分别给出 0-100 分，输出 JSON："
            "{\"overall_score\":0,\"dimensions\":{\"logic\":0,\"novelty\":0,\"evidence\":0,\"methodology\":0,\"writing\":0},\"summary\":\"\"}.\n"
            f"评分标准：{json.dumps(rubric or DEFAULT_RUBRIC, ensure_ascii=False)}\n\n{content[:50000]}"
        )
        started = self._now()
        raw = client.complete(system=self._active_system_prompt(), prompt=prompt, model=model)
        parsed = self._parse_json(raw)
        score = self._score_value(parsed.get("overall_score", parsed.get("score")))
        if score is None:
            raise ValueError("模型未返回 overall_score")
        dimensions = self._normalise_dimensions(parsed.get("dimensions") or {})
        saved = self.repository.save_score(
            project_id=project_id, manuscript_id=manuscript_id, version_no=int(version_no),
            review_id=None, overall_score=score, rubric=rubric or DEFAULT_RUBRIC,
            dimensions=dimensions, evaluator=f"{provider}:{model}",
        )
        self.repository.record_trace(
            project_id=project_id, stage="P8", agent_name="HistoricalScorer",
            provider=provider, model=model, input_sha256=input_hash,
            output_sha256=self._sha256(str(raw)), status="COMPLETED",
            started_at=started, completed_at=self._now(),
            metrics={"version_no": int(version_no), "overall_score": score},
        )
        self.repository.record_experience(
            project_id=project_id, stage="P8", agent_name="HistoricalScorer",
            experience_type="MANUSCRIPT_SCORE", title=f"稿件 V{version_no} 历史评分",
            lesson=str(parsed.get("summary") or "完成历史版本质量评分。"),
            context={"manuscript_id": manuscript_id, "version_no": int(version_no)},
            outcome={"score_id": saved["id"], "overall_score": score, "dimensions": dimensions},
            evidence=[{"input_sha256": input_hash}], confidence=0.8,
            source_entity_type="manuscript_score", source_entity_id=saved["id"],
        )
        return {**saved, "summary": str(parsed.get("summary") or "")}

    def list_scores(self, project_id: str, manuscript_id: str) -> list[dict]:
        return self.repository.list_scores(project_id, manuscript_id)

    def list_feedback_examples(self, project_id: str, status: str = "ALL") -> list[dict]:
        return self.repository.list_feedback_examples(project_id, status=status)

    def review_feedback_example(self, example_id: str, *, approve: bool, reviewer: str = "human") -> dict:
        return self.repository.review_feedback_example(
            example_id, status="APPROVED" if approve else "REJECTED", reviewer=reviewer,
        )

    def export_feedback_jsonl(self, project_id: str, *, approved_only: bool = True) -> str:
        status = "APPROVED" if approved_only else "ALL"
        examples = self.repository.list_feedback_examples(project_id, status=status, limit=5000)
        return "\n".join(json.dumps({
            "input": item["input_text"], "target": item["target_text"],
            "label": item["label"], "provenance": item["provenance"],
            "project_id": item["project_id"], "manuscript_id": item["manuscript_id"],
        }, ensure_ascii=False) for item in examples)

    def list_experiences(self, project_id: str, *, include_approved_global: bool = True,
                         experience_type: str | None = None) -> list[dict]:
        return self.repository.list_experiences(
            project_id, include_approved_global=include_approved_global,
            experience_type=experience_type,
        )
