"""Stable paper-family identity shared by P3 weak and P8 mentor evidence."""
from __future__ import annotations

import hashlib
import ntpath


def paper_family_id_from_path(project_id: str, original_path: str) -> str:
    """Return one stable ID for all revisions stored in the same source folder.

    The path is used only as a grouping key. It is never written back to P3
    records. Windows paths are normalized with ntpath on every platform so
    offline tests and Windows production compute identical IDs.
    """
    project = str(project_id or "").strip()
    raw = str(original_path or "").strip().strip('"')
    if not project or not raw:
        return ""

    raw = raw.replace("/", "\\")
    normalized = ntpath.normcase(ntpath.normpath(raw))
    parent = ntpath.dirname(normalized)
    if not parent or parent in {".", "\\"}:
        return ""

    payload = f"ScholarRSI-PaperFamily-v1\0{project}\0{parent}".encode("utf-8")
    return "pf_" + hashlib.sha256(payload).hexdigest()[:32]
