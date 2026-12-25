"""Restore a managed P2 backup. The desktop application must be closed."""
import argparse
import json
import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from scholar_rsi.storage import BackupService, Database


def main():
    parser = argparse.ArgumentParser(description="Restore ScholarRSI P2 database backup")
    parser.add_argument("--database", required=True, help="Path to data/core/scholar_rsi.sqlite3")
    parser.add_argument("--backup-dir", required=True, help="Managed backup directory")
    parser.add_argument("--backup", required=True, help="Backup file inside backup-dir")
    parser.add_argument("--confirm", action="store_true", help="Explicitly confirm database replacement")
    args = parser.parse_args()
    if not args.confirm:
        parser.error("恢复会替换当前数据库；确认应用已关闭后追加 --confirm")
    db = Database(Path(args.database))
    service = BackupService(db, Path(args.backup_dir))
    result = service.restore_backup(args.backup, confirm=True)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
