"""Run the UI flows against an isolated library, with a deterministic offline reply."""

import subprocess
import sys
import tempfile
import threading
from pathlib import Path

import pymupdf as fitz

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from scholar_rsi.app.bootstrap import LocalServer, P2Runtime, Workbench


class Offline:
    def complete(self, system, prompt):
        if '"checks"' in system and "refs" in system:
            return '{"text":"优先核对主要结论的比较口径。","checks":[{"rule":"明确比较对象和条件","basis":"一条对照组意见","scope":"实验结论","exception":"仅描述假设","test":"核对原始实验记录","refs":[1]}]}'
        if '"topics"' in system:
            return '{"topics":["图表说明"]}'
        if "cross-paper-lessons" in system:
            return '{"rule":"核对实验条件","scope":"比较","exception":"理论","test":"第三份样稿"}'
        return "已完成离线评审"


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        pdf = Path(tmp) / "review.pdf"
        with fitz.open() as doc:
            page = doc.new_page()
            page.add_text_annot((60, 80), "Figure needs labels")
            doc.save(pdf)
        runtime = P2Runtime.from_project_root(Path(tmp))
        try:
            with LocalServer(Workbench(runtime, ROOT, Offline()), 0) as server:
                thread = threading.Thread(target=server.serve_forever, daemon=True)
                thread.start()
                try:
                    subprocess.run(
                        [
                            "node",
                            str(Path(__file__).with_name("check_workbench.cjs")),
                            server.url,
                            str(pdf),
                            *sys.argv[1:],
                        ],
                        check=True,
                    )
                finally:
                    server.shutdown()
                    thread.join()
        finally:
            runtime.shutdown()
