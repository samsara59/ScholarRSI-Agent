"""Print a read-only P2 database health report."""
import json
import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))
from scholar_rsi.services.runtime import P2Runtime

if __name__ == "__main__":
    runtime = P2Runtime.from_project_root()
    print(json.dumps(runtime.health_report(), ensure_ascii=False, indent=2))
    runtime.shutdown()
