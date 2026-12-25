"""Recheck confirmed feedback in the library once, without calling a model."""
import argparse
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from scholar_rsi.services.runtime import P2Runtime


def main():
    parser = argparse.ArgumentParser(description="扫描本地评审意见，生成待确认经验")
    parser.add_argument("--project", help="只检查指定项目 ID")
    args = parser.parse_args()
    runtime = P2Runtime.from_project_root(ROOT)
    try:
        before = len(runtime.system_rsi.list_candidates())
        ids = [p["id"] for p in runtime.projects.list()]
        if args.project and args.project not in ids:
            parser.error("未找到项目")
        for project in [args.project] if args.project else ids:
            runtime.orchestrator.autonomous_scheduler_tick(project)
        print("新增候选经验", len(runtime.system_rsi.list_candidates()) - before)
    finally:
        runtime.shutdown()


if __name__ == "__main__":
    main()
