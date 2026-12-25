"""Create/verify a backup of the official P2 SQLite database.

This script intentionally uses sqlite3 directly so it can back up a schema-v1
P2 database BEFORE P3's additive schema migration is applied.
"""

import argparse
import hashlib
import json
import sqlite3
from datetime import datetime
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB = ROOT / "data" / "core" / "scholar_rsi.sqlite3"
if not DEFAULT_DB.exists() and (ROOT / "ScholarRSI-Data" / DEFAULT_DB.relative_to(ROOT)).is_file():
    DEFAULT_DB = ROOT / "ScholarRSI-Data" / DEFAULT_DB.relative_to(ROOT)
DEFAULT_BACKUP_DIR = DEFAULT_DB.parent / "backups"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify(path: Path) -> dict:
    manifest_path = path.with_suffix(path.suffix + ".json")
    if not path.is_file() or not manifest_path.is_file():
        raise FileNotFoundError("备份文件或 JSON 清单不存在")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    actual = sha256(path)
    if actual != manifest.get("sha256"):
        raise ValueError("备份 SHA256 校验失败")
    conn = sqlite3.connect(str(path))
    try:
        integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
    finally:
        conn.close()
    if integrity != "ok":
        raise ValueError(f"SQLite integrity_check 失败：{integrity}")
    return {**manifest, "verified_sha256": actual, "integrity_check": integrity}


def create_backup(database: Path, backup_dir: Path) -> dict:
    if not database.is_file():
        raise FileNotFoundError(f"P2 数据库不存在：{database}")
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    target = backup_dir / f"scholar_rsi_{stamp}.sqlite3"
    source = sqlite3.connect(str(database))
    destination = sqlite3.connect(str(target))
    try:
        source.backup(destination)
        destination.commit()
    finally:
        destination.close()
        source.close()

    conn = sqlite3.connect(str(target))
    try:
        integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
        table_count = conn.execute(
            "SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
        ).fetchone()[0]
        version = conn.execute("PRAGMA user_version").fetchone()[0]
    finally:
        conn.close()
    if integrity != "ok":
        target.unlink(missing_ok=True)
        raise RuntimeError(f"备份完整性检查失败：{integrity}")

    manifest = {
        "database": str(database.resolve()),
        "backup": target.name,
        "sha256": sha256(target),
        "integrity_check": integrity,
        "table_count": table_count,
        "sqlite_user_version": version,
        "reason": "pre_migration_or_manual",
        "created_at": datetime.now().astimezone().isoformat(timespec="seconds"),
    }
    manifest_path = target.with_suffix(target.suffix + ".json")
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return {**manifest, "path": str(target), "manifest_path": str(manifest_path)}


def main():
    parser = argparse.ArgumentParser(description="ScholarRSI ScholarRSI database backup")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--backup-dir", type=Path, default=DEFAULT_BACKUP_DIR)
    parser.add_argument("--verify", type=Path, help="验证指定的备份文件")
    args = parser.parse_args()

    if args.verify:
        result = verify(args.verify.expanduser().resolve())
        print("[PASS] 备份校验通过")
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return

    result = create_backup(
        args.db.expanduser().resolve(),
        args.backup_dir.expanduser().resolve(),
    )
    print("[PASS] ScholarRSI 正式数据库备份创建成功")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
