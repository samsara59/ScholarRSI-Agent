"""Deterministic document parsers for ScholarRSI P3.

Parsers extract source text and structural anchors only. They do not invent
scientific claims; model-based knowledge extraction is a separate service.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import re
from pathlib import Path
from typing import Any
import zipfile
import xml.etree.ElementTree as ET


PARSER_VERSION = "p3.1.0"
DOI_RE = re.compile(r"\b10\.\d{4,9}/[-._;()/:A-Z0-9]+\b", re.I)
YEAR_RE = re.compile(r"\b(19\d{2}|20[0-3]\d)\b")

SECTION_TYPES = {
    "abstract": "ABSTRACT",
    "摘要": "ABSTRACT",
    "introduction": "INTRODUCTION",
    "引言": "INTRODUCTION",
    "绪论": "INTRODUCTION",
    "related work": "RELATED_WORK",
    "related works": "RELATED_WORK",
    "background": "RELATED_WORK",
    "相关工作": "RELATED_WORK",
    "研究现状": "RELATED_WORK",
    "method": "METHOD",
    "methods": "METHOD",
    "methodology": "METHOD",
    "proposed method": "METHOD",
    "方法": "METHOD",
    "实验方法": "METHOD",
    "experiment": "EXPERIMENTS",
    "experiments": "EXPERIMENTS",
    "experimental setup": "EXPERIMENTS",
    "实验": "EXPERIMENTS",
    "实验设置": "EXPERIMENTS",
    "results": "RESULTS",
    "result": "RESULTS",
    "结果": "RESULTS",
    "discussion": "DISCUSSION",
    "讨论": "DISCUSSION",
    "conclusion": "CONCLUSION",
    "conclusions": "CONCLUSION",
    "结论": "CONCLUSION",
    "references": "REFERENCES",
    "bibliography": "REFERENCES",
    "参考文献": "REFERENCES",
}


@dataclass
class ParseResult:
    parser_name: str
    parser_version: str = PARSER_VERSION
    metadata: dict[str, Any] = field(default_factory=dict)
    sections: list[dict[str, Any]] = field(default_factory=list)
    annotations: list[dict[str, Any]] = field(default_factory=list)
    references: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _clean_doi(value: str) -> str:
    return value.rstrip(".,;:)]}>")


def _extract_doi(text: str) -> str:
    match = DOI_RE.search(text or "")
    return _clean_doi(match.group(0)) if match else ""


def _language(text: str) -> str:
    if re.search(r"[\u4e00-\u9fff]", text or ""):
        return "zh"
    return "en" if text and re.search(r"[A-Za-z]", text) else ""


def _section_type(heading: str) -> str:
    key = re.sub(r"^\s*\d+(?:\.\d+)*[.)]?\s*", "", heading or "")
    key = re.sub(r"[\s:：]+$", "", key).strip().casefold()
    for label, section_type in SECTION_TYPES.items():
        if key == label or key.startswith(label + " "):
            return section_type
    return "OTHER"


def _heading_candidate(line: str) -> bool:
    value = re.sub(r"\s+", " ", line.strip())
    if not value or len(value) > 110:
        return False
    if len(value.split()) > 12:
        return False
    return _section_type(value) != "OTHER"


def _sections_from_pages(pages: list[tuple[int, str]]) -> list[dict]:
    sections: list[dict] = []
    current = {
        "heading": "正文",
        "section_type": "OTHER",
        "content": [],
        "page_start": None,
        "page_end": None,
        "locator": {},
    }

    def flush():
        content = "\n".join(current["content"]).strip()
        if content:
            sections.append({
                "section_index": len(sections),
                "heading": current["heading"],
                "section_type": current["section_type"],
                "content": content,
                "page_start": current["page_start"],
                "page_end": current["page_end"],
                "locator": current["locator"],
                "content_hash": hashlib.sha256(content.encode("utf-8")).hexdigest(),
            })

    for page_number, page_text in pages:
        for raw_line in (page_text or "").splitlines():
            line = raw_line.strip()
            if not line:
                continue
            if _heading_candidate(line):
                flush()
                current = {
                    "heading": line,
                    "section_type": _section_type(line),
                    "content": [],
                    "page_start": page_number,
                    "page_end": page_number,
                    "locator": {"page_start": page_number, "page_end": page_number},
                }
            else:
                if current["page_start"] is None:
                    current["page_start"] = page_number
                current["page_end"] = page_number
                current["content"].append(line)
    flush()

    if not sections:
        joined = "\n".join(text for _, text in pages).strip()
        if joined:
            sections.append({
                "section_index": 0,
                "heading": "全文",
                "section_type": "OTHER",
                "content": joined,
                "page_start": pages[0][0] if pages else None,
                "page_end": pages[-1][0] if pages else None,
                "locator": {},
                "content_hash": hashlib.sha256(joined.encode("utf-8")).hexdigest(),
            })
    return sections


def _references_from_sections(sections: list[dict]) -> list[dict]:
    references = []
    for section in sections:
        if section.get("section_type") != "REFERENCES":
            continue
        lines = [line.strip() for line in section.get("content", "").splitlines() if line.strip()]
        groups: list[str] = []
        current: list[str] = []
        for line in lines:
            starts_new = bool(
                re.match(r"^(?:\[\s*\d+\s*\]|\d{1,3}[.)])\s+", line)
                or re.match(r"^\\bibitem(?:\[[^\]]+\])?\{", line)
                or line.startswith("@")
            )
            if starts_new and current:
                groups.append(" ".join(current))
                current = []
            current.append(line)
        if current:
            groups.append(" ".join(current))
        if not groups and section.get("content"):
            groups = [section["content"]]
        for raw in groups:
            doi = _extract_doi(raw)
            year_match = YEAR_RE.search(raw)
            references.append({
                "reference_index": len(references),
                "raw_text": raw,
                "doi": doi,
                "title": "",
                "authors": [],
                "publication_year": int(year_match.group(1)) if year_match else None,
                "metadata": {},
            })
    return references


def _metadata_from_text(text: str) -> dict:
    """Extract safe document metadata without guessing a publication year.

    A year anywhere in a manuscript may belong to a cited reference, review
    date, or revision history. Keep candidates for later review; only trusted
    bibliographic sources (for example Crossref) should populate
    ``publication_year`` automatically.
    """
    years = sorted({int(match.group(1)) for match in YEAR_RE.finditer(text or "")})
    return {
        "doi": _extract_doi(text),
        "publication_year_candidates": years,
        "language": _language(text),
    }


def _valid_document_title(value: Any) -> bool:
    title = re.sub(r"\s+", " ", str(value or "")).strip()
    if not title or len(title) < 5 or len(title) > 500:
        return False
    if re.fullmatch(r"[\d\W_]+", title):
        return False
    if title.casefold() in {"untitled", "unknown", "none", "null", "document", "1"}:
        return False
    if re.fullmatch(r"(?:abstract|introduction|references|contents|目录|摘要|引言|参考文献)", title, re.I):
        return False
    return True


def _infer_front_page_title(page_text: str) -> str:
    """Return a conservative first-page title candidate, or an empty string."""
    rejected = re.compile(
        r"^(?:\d+|page\s+\d+|abstract|introduction|keywords?|doi\s*:|"
        r"received|accepted|available online|copyright|\d{4}[-/.年])",
        re.I,
    )
    candidates = []
    for raw in (page_text or "").splitlines()[:24]:
        line = re.sub(r"\s+", " ", raw).strip(" \t-–—")
        if not _valid_document_title(line) or rejected.search(line):
            continue
        if len(line.split()) < 3 and not re.search(r"[\u4e00-\u9fff]{8,}", line):
            continue
        if line.endswith((".", ";", ":")):
            continue
        candidates.append(line)
    if not candidates:
        return ""
    # Avoid stitching unrelated lines: use the strongest single line.
    return max(candidates, key=lambda value: (min(len(value), 180), len(value.split())))


def _context_window(page_text: str, quote: str, radius: int = 360) -> tuple[str, float, str]:
    """Return surrounding page text for a quote with an auditable method."""
    page_text = str(page_text or "")
    quote = str(quote or "").strip()
    if not page_text.strip():
        return "", 0.0, "NO_PAGE_TEXT"
    if not quote:
        return page_text[: radius * 2], 0.25, "PAGE_FALLBACK_NO_QUOTE"

    def collapse_with_offsets(value: str):
        chars, offsets = [], []
        in_space = False
        for index, char in enumerate(value):
            if char.isspace():
                if not in_space:
                    chars.append(" ")
                    offsets.append(index)
                in_space = True
            else:
                chars.append(char)
                offsets.append(index)
                in_space = False
        return "".join(chars).strip(), offsets

    normalized_page, offsets = collapse_with_offsets(page_text)
    normalized_quote = re.sub(r"\s+", " ", quote).strip()
    match_at = normalized_page.casefold().find(normalized_quote.casefold())
    if match_at >= 0 and offsets:
        start_norm = max(0, match_at - radius)
        end_norm = min(len(offsets), match_at + len(normalized_quote) + radius)
        start = offsets[start_norm]
        end = offsets[end_norm - 1] + 1
        return page_text[start:end].strip(), 0.95, "NORMALIZED_QUOTE_WINDOW"

    # If extraction order prevents exact matching, retain the full page as
    # context but explicitly lower confidence; do not pretend it is anchored.
    return page_text[: radius * 4].strip(), 0.35, "PAGE_FALLBACK_QUOTE_NOT_FOUND"


class PDFParser:
    name = "pymupdf_pdf"

    def parse(self, path: Path) -> ParseResult:
        try:
            import fitz
        except ImportError as exc:
            raise RuntimeError("PDF 解析依赖 PyMuPDF；请安装 requirements.txt") from exc

        result = ParseResult(parser_name=self.name)
        pages: list[tuple[int, str]] = []
        all_text = []
        try:
            document = fitz.open(str(path))
        except Exception as exc:
            raise ValueError(f"无法打开 PDF：{exc}") from exc

        with document:
            raw_meta = document.metadata or {}
            for key in ("author", "subject", "keywords", "creationDate", "modDate"):
                value = raw_meta.get(key)
                if value:
                    result.metadata[key] = value
            raw_title = raw_meta.get("title")
            if _valid_document_title(raw_title):
                result.metadata["title"] = str(raw_title).strip()
                result.metadata["title_is_fallback"] = False
                result.metadata["title_source"] = "PDF_METADATA"
                result.metadata["title_verification_status"] = "NEEDS_HUMAN_CONFIRMATION"

            for page_index in range(len(document)):
                page = document[page_index]
                text = page.get_text("text") or ""
                pages.append((page_index + 1, text))
                all_text.append(text)

                for annot in page.annots() or []:
                    info = annot.info or {}
                    rect = annot.rect
                    try:
                        quote = page.get_textbox(rect).strip()
                    except Exception:
                        quote = ""
                    page_context, context_confidence, context_method = _context_window(
                        text, quote
                    )
                    kind = annot.type[1] if annot.type else "UNKNOWN"
                    comment = str(info.get("content") or "").strip()
                    result.annotations.append({
                        "annotation_type": f"PDF_{kind.upper()}",
                        "author": str(info.get("title") or ""),
                        "source_date": str(info.get("creationDate") or ""),
                        "comment_text": comment,
                        "quoted_text": quote,
                        "page_number": page_index + 1,
                        "location": {
                            "rect": [float(rect.x0), float(rect.y0), float(rect.x1), float(rect.y1)],
                            "page_width": float(page.rect.width),
                            "page_height": float(page.rect.height),
                        },
                        "anchor_context": page_context,
                        "anchor_confidence": context_confidence,
                        "raw": {
                            "annotation_type": kind,
                            "anchor_context_method": context_method,
                            "subject": str(info.get("subject") or ""),
                            "name": str(info.get("name") or ""),
                        },
                    })

        full_text = "\n".join(all_text)
        if not full_text.strip():
            raise ValueError(
                "PDF 未提取到可选文本，可能是扫描版或受保护文件；当前 P3 不执行 OCR"
            )
        result.sections = _sections_from_pages(pages)
        result.references = _references_from_sections(result.sections)
        inferred = _metadata_from_text(full_text)
        for key, value in inferred.items():
            if value and not result.metadata.get(key):
                result.metadata[key] = value

        abstract = next(
            (s["content"] for s in result.sections if s["section_type"] == "ABSTRACT"),
            "",
        )
        if abstract:
            result.metadata["abstract"] = abstract[:12000]
        if not _valid_document_title(result.metadata.get("title")):
            first_page = pages[0][1] if pages else ""
            inferred_title = _infer_front_page_title(first_page)
            result.metadata["title"] = inferred_title or path.stem
            result.metadata["title_is_fallback"] = not bool(inferred_title)
            result.metadata["title_source"] = (
                "FIRST_PAGE_HEURISTIC" if inferred_title else "FILENAME_FALLBACK"
            )
            result.metadata["title_verification_status"] = "NEEDS_HUMAN_CONFIRMATION"
        if not result.metadata.get("authors") and result.metadata.get("author"):
            result.metadata["authors"] = [
                x.strip() for x in re.split(r"[;,]", result.metadata["author"]) if x.strip()
            ]
        result.metadata["page_count"] = len(pages)
        result.metadata["word_count"] = len(re.findall(r"\S+", full_text))
        result.metadata["tracked_insertions"] = 0
        result.metadata["tracked_deletions"] = 0
        return result


class DOCXParser:
    name = "python_docx"

    W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    COMMENT_RE = re.compile(r"^word/comments\d*\.xml$", re.I)

    def _comments(self, path: Path) -> tuple[list[dict], int, int]:
        comments: list[dict] = []
        anchor_context: dict[str, list[str]] = {}
        insertions = deletions = 0
        try:
            with zipfile.ZipFile(path) as archive:
                names = set(archive.namelist())
                if "word/document.xml" not in names:
                    return comments, 0, 0
                root = ET.fromstring(archive.read("word/document.xml"))
                insertions = sum(1 for _ in root.iter(self.W + "ins"))
                deletions = sum(1 for _ in root.iter(self.W + "del"))
                for paragraph in root.iter(self.W + "p"):
                    ids = set()
                    for element in paragraph.iter():
                        if element.tag in (
                            self.W + "commentRangeStart",
                            self.W + "commentRangeEnd",
                            self.W + "commentReference",
                        ):
                            value = element.get(self.W + "id")
                            if value is not None:
                                ids.add(value)
                    context = "".join(
                        element.text or "" for element in paragraph.iter(self.W + "t")
                    ).strip()
                    for comment_id in ids:
                        if context:
                            anchor_context.setdefault(comment_id, [])
                            if context not in anchor_context[comment_id]:
                                anchor_context[comment_id].append(context)

                for name in sorted(names):
                    if not self.COMMENT_RE.fullmatch(name):
                        continue
                    comments_root = ET.fromstring(archive.read(name))
                    for node in comments_root.iter(self.W + "comment"):
                        comment_id = node.get(self.W + "id", "")
                        paragraphs = [
                            "".join(el.text or "" for el in p.iter(self.W + "t")).strip()
                            for p in node.iter(self.W + "p")
                        ]
                        comment_text = "\n".join(x for x in paragraphs if x)
                        context = "\n".join(anchor_context.get(comment_id, []))
                        comments.append({
                            "annotation_type": "WORD_COMMENT",
                            "author": node.get(self.W + "author", ""),
                            "source_date": node.get(self.W + "date", ""),
                            "comment_text": comment_text,
                            "quoted_text": context,
                            "page_number": None,
                            "location": {"comment_id": comment_id, "xml_part": name},
                            "anchor_context": context,
                            "anchor_confidence": 0.8 if context else 0.25,
                            "raw": {"comment_id": comment_id, "xml_part": name},
                        })
        except (zipfile.BadZipFile, ET.ParseError):
            raise ValueError("DOCX 批注 XML 结构损坏")
        return comments, insertions, deletions

    def parse(self, path: Path) -> ParseResult:
        try:
            from docx import Document
        except ImportError as exc:
            raise RuntimeError("Word 解析依赖 python-docx；请安装 requirements.txt") from exc

        try:
            document = Document(str(path))
        except Exception as exc:
            raise ValueError(f"无法打开 Word 文档：{exc}") from exc

        result = ParseResult(parser_name=self.name)
        props = document.core_properties
        for key in ("title", "author", "subject", "keywords", "created", "modified"):
            value = getattr(props, key, None)
            if value:
                result.metadata[key] = value.isoformat() if hasattr(value, "isoformat") else str(value)

        sections: list[dict] = []
        current = {"heading": "正文", "section_type": "OTHER", "content": []}

        def flush():
            content = "\n".join(current["content"]).strip()
            if content:
                sections.append({
                    "section_index": len(sections),
                    "heading": current["heading"],
                    "section_type": current["section_type"],
                    "content": content,
                    "page_start": None,
                    "page_end": None,
                    "locator": {"paragraph_start": 0, "paragraph_end": 0},
                    "content_hash": hashlib.sha256(content.encode("utf-8")).hexdigest(),
                })

        paragraph_counter = 0
        for paragraph in document.paragraphs:
            text = paragraph.text.strip()
            if not text:
                paragraph_counter += 1
                continue
            style_name = getattr(paragraph.style, "name", "") or ""
            is_heading = style_name.lower().startswith("heading") or _heading_candidate(text)
            if is_heading:
                flush()
                current = {
                    "heading": text,
                    "section_type": _section_type(text),
                    "content": [],
                }
            else:
                current["content"].append(text)
            paragraph_counter += 1

        for table_index, table in enumerate(document.tables):
            rows = []
            for row in table.rows:
                rows.append(" | ".join(cell.text.strip().replace("\n", " / ") for cell in row.cells))
            if rows:
                current["content"].append(
                    f"[表格 {table_index + 1}]\n" + "\n".join(rows)
                )
        flush()
        result.sections = sections

        result.annotations, insertions, deletions = self._comments(path)
        full_text = "\n".join(s["content"] for s in sections)
        inferred = _metadata_from_text(full_text)
        for key, value in inferred.items():
            if value and not result.metadata.get(key):
                result.metadata[key] = value
        abstract = next((s["content"] for s in sections if s["section_type"] == "ABSTRACT"), "")
        if abstract:
            result.metadata["abstract"] = abstract[:12000]
        if not result.metadata.get("title"):
            first = next((p.text.strip() for p in document.paragraphs if p.text.strip()), "")
            if first:
                result.metadata["title"] = first[:500]
        if result.metadata.get("author"):
            result.metadata["authors"] = [result.metadata["author"]]
        result.metadata["tracked_insertions"] = insertions
        result.metadata["tracked_deletions"] = deletions
        result.metadata["word_count"] = len(re.findall(r"\S+", full_text))
        result.references = _references_from_sections(sections)
        return result


class TextParser:
    name = "plain_text"

    def parse(self, path: Path, extension: str | None = None) -> ParseResult:
        text = path.read_text(encoding="utf-8-sig", errors="replace")
        pages = [(1, text)]
        result = ParseResult(parser_name=self.name)
        source_extension = (extension or path.suffix).lower()
        if source_extension in {".md", ".markdown"}:
            sections = []
            current = {"heading": "正文", "section_type": "OTHER", "content": []}
            def flush():
                content = "\n".join(current["content"]).strip()
                if content:
                    sections.append({
                        "section_index": len(sections), "heading": current["heading"],
                        "section_type": current["section_type"], "content": content,
                        "page_start": 1, "page_end": 1, "locator": {},
                        "content_hash": hashlib.sha256(content.encode("utf-8")).hexdigest(),
                    })
            for line in text.splitlines():
                match = re.match(r"^\s{0,3}#{1,6}\s+(.+?)\s*#*\s*$", line)
                if match:
                    flush()
                    heading = match.group(1).strip()
                    current = {"heading": heading, "section_type": _section_type(heading), "content": []}
                else:
                    current["content"].append(line)
            flush()
            result.sections = sections
        else:
            result.sections = _sections_from_pages(pages)
        result.metadata = _metadata_from_text(text)
        result.metadata["title"] = next((x.strip() for x in text.splitlines() if x.strip()), path.stem)[:500]
        result.metadata["word_count"] = len(re.findall(r"\S+", text))
        result.references = _references_from_sections(result.sections)
        return result


class LaTeXParser:
    name = "latex_source"

    @staticmethod
    def _balanced_group(text: str, start: int) -> tuple[str, int]:
        while start < len(text) and text[start].isspace():
            start += 1
        # LaTeX commands may have an optional short title before the required
        # braced argument, e.g. \\section[Short]{Long}.
        if start < len(text) and text[start] == "[":
            depth = 1
            cursor = start + 1
            while cursor < len(text) and depth:
                if text[cursor] == "[":
                    depth += 1
                elif text[cursor] == "]":
                    depth -= 1
                cursor += 1
            start = cursor
            while start < len(text) and text[start].isspace():
                start += 1
        if start >= len(text) or text[start] != "{":
            return "", start
        depth = 0
        for index in range(start, len(text)):
            if text[index] == "{" and (index == 0 or text[index - 1] != "\\"):
                depth += 1
            elif text[index] == "}" and (index == 0 or text[index - 1] != "\\"):
                depth -= 1
                if depth == 0:
                    return text[start + 1:index], index + 1
        return text[start + 1:], len(text)

    def parse(self, path: Path) -> ParseResult:
        raw = path.read_text(encoding="utf-8-sig", errors="replace")
        # Remove comments while preserving escaped percent signs.
        text = re.sub(r"(?<!\\)%.*", "", raw)
        result = ParseResult(parser_name=self.name)
        for command, key in ((r"\\title", "title"), (r"\\author", "author"), (r"\\date", "date")):
            match = re.search(command, text)
            if match:
                value, _ = self._balanced_group(text, match.end())
                if value:
                    result.metadata[key] = re.sub(r"\\[A-Za-z]+\*?(?:\[[^\]]*\])?", " ", value).strip()
        abstract_match = re.search(r"\\begin\{abstract\}(.*?)\\end\{abstract\}", text, re.S)
        if abstract_match:
            result.metadata["abstract"] = abstract_match.group(1).strip()

        heading_matches = list(re.finditer(
            r"\\(section|subsection|subsubsection|chapter)\*?", text
        ))
        sections = []
        if heading_matches:
            for idx, match in enumerate(heading_matches):
                heading, body_start = self._balanced_group(text, match.end())
                body_end = heading_matches[idx + 1].start() if idx + 1 < len(heading_matches) else len(text)
                body = text[body_start:body_end].strip()
                if heading.lower() == "references" or heading.lower() == "bibliography":
                    section_type = "REFERENCES"
                else:
                    section_type = _section_type(heading)
                if body:
                    sections.append({
                        "section_index": len(sections), "heading": heading.strip(),
                        "section_type": section_type, "content": body,
                        "page_start": None, "page_end": None,
                        "locator": {"latex_command": match.group(0)},
                        "content_hash": hashlib.sha256(body.encode("utf-8")).hexdigest(),
                    })
        if abstract_match:
            sections.insert(0, {
                "section_index": 0, "heading": "Abstract", "section_type": "ABSTRACT",
                "content": abstract_match.group(1).strip(), "page_start": None,
                "page_end": None, "locator": {"environment": "abstract"},
                "content_hash": hashlib.sha256(abstract_match.group(1).strip().encode("utf-8")).hexdigest(),
            })
            for i, section in enumerate(sections):
                section["section_index"] = i
        if not sections:
            sections = _sections_from_pages([(1, text)])
        result.sections = sections
        result.metadata.update(_metadata_from_text(text))
        result.metadata["title"] = result.metadata.get("title") or path.stem
        if result.metadata.get("author"):
            result.metadata["authors"] = [x.strip() for x in re.split(r"\\\\and|,|;", result.metadata["author"]) if x.strip()]
        result.metadata["word_count"] = len(re.findall(r"\S+", text))
        result.references = _references_from_sections(sections)
        bibitems = re.findall(r"\\bibitem(?:\[[^\]]+\])?\{[^}]+\}\s*(.+?)(?=\\bibitem|\\end\{thebibliography\})", text, re.S)
        if bibitems:
            result.references = []
            for raw_ref in bibitems:
                raw_ref = re.sub(r"\s+", " ", raw_ref).strip()
                year_match = YEAR_RE.search(raw_ref)
                result.references.append({
                    "reference_index": len(result.references), "raw_text": raw_ref,
                    "doi": _extract_doi(raw_ref), "title": "", "authors": [],
                    "publication_year": int(year_match.group(1)) if year_match else None,
                    "metadata": {},
                })
        return result


class ParserRegistry:
    def __init__(self):
        self._parsers = {
            ".pdf": PDFParser(),
            ".docx": DOCXParser(),
            ".docm": DOCXParser(),
            ".tex": LaTeXParser(),
            ".md": TextParser(),
            ".markdown": TextParser(),
            ".txt": TextParser(),
            ".bib": TextParser(),
        }

    def get(self, extension: str):
        parser = self._parsers.get(extension.lower())
        if parser is None:
            raise ValueError(f"暂不支持该文献格式：{extension}")
        return parser

    def supported_extensions(self) -> tuple[str, ...]:
        return tuple(sorted(self._parsers))
