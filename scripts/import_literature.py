"""Import one supported research source into the official P2 database."""

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from scholar_rsi.services.runtime import P2Runtime


def main():
    parser = argparse.ArgumentParser(description="ScholarRSI P3 Literature Import")
    parser.add_argument("--file", required=True, help="PDF/DOCX/DOCM/TEX/MD/TXT/BIB 文件")
    parser.add_argument("--project-id", required=True, help="目标科研项目 ID")
    parser.add_argument("--title", help="可选标题；默认从文件名开始，解析后补全文档元数据")
    parser.add_argument(
        "--kind",
        choices=["PAPER", "THESIS", "TECHNICAL_REPORT", "PREPRINT"],
        default="PAPER",
    )
    parser.add_argument("--root", type=Path, default=ROOT)
    args = parser.parse_args()

    project_root = args.root.expanduser().resolve()
    db_path = P2Runtime.library_path(project_root)
    if not db_path.is_file():
        parser.error(f"正式 P2 数据库不存在：{db_path}")

    runtime = P2Runtime.from_project_root(project_root)
    try:
        result = runtime.literature.import_file(
            args.file,
            args.project_id,
            title=args.title,
            source_kind=args.kind,
        )
        print("[PASS]" if result["created"] else "[EXISTS]", result["title"])
        print("Source ID:", result["id"])
        print("Project ID:", result["project_id"])
        print("Extension:", result["extension"])
        print("SHA256:", result["sha256"])
        print("Stored at:", result["relative_path"])
        runtime.literature.parse_source(result["id"])
    finally:
        runtime.shutdown(backup=False)


if __name__ == "__main__":
    main()
