"""Verified SQLite backups with retention management."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import datetime
from pathlib import Path

from .database import Database


class BackupService:
    def __init__(self, database: Database, backup_dir: str | Path, keep: int = 14):
        self.database = database
        self.backup_dir = Path(backup_dir).resolve()
        self.backup_dir.mkdir(parents=True, exist_ok=True)
        self.keep = max(2, int(keep))

    @staticmethod
    def _sha256(path: Path) -> str:
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()

    def create_backup(self, reason: str = "manual") -> dict:
        self.database.checkpoint()
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        target = self.backup_dir / f"scholar_rsi_{stamp}.sqlite3"
        source = sqlite3.connect(str(self.database.path))
        destination = sqlite3.connect(str(target))
        try:
            source.backup(destination)
            destination.commit()
        finally:
            destination.close()
            source.close()
        check = sqlite3.connect(str(target))
        try:
            integrity = check.execute("PRAGMA integrity_check").fetchone()[0]
            tables = check.execute(
                "SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            ).fetchone()[0]
        finally:
            check.close()
        if integrity != "ok":
            target.unlink(missing_ok=True)
            raise RuntimeError(f"备份完整性检查失败：{integrity}")
        digest = self._sha256(target)
        manifest = {
            "database": str(self.database.path),
            "backup": target.name,
            "sha256": digest,
            "integrity_check": integrity,
            "table_count": tables,
            "reason": reason,
            "created_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        }
        manifest_path = target.with_suffix(target.suffix + ".json")
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        self._rotate()
        return {**manifest, "path": str(target), "manifest_path": str(manifest_path)}

    def _rotate(self) -> None:
        backups = sorted(self.backup_dir.glob("scholar_rsi_*.sqlite3"), key=lambda p: p.stat().st_mtime, reverse=True)
        for old in backups[self.keep:]:
            old.unlink(missing_ok=True)
            old.with_suffix(old.suffix + ".json").unlink(missing_ok=True)

    def backup_if_due(self, interval_hours: int = 24) -> dict | None:
        existing = sorted(self.backup_dir.glob("scholar_rsi_*.sqlite3"), key=lambda p: p.stat().st_mtime, reverse=True)
        if existing:
            age_hours = (datetime.now().timestamp() - existing[0].stat().st_mtime) / 3600
            if age_hours < interval_hours:
                return None
        return self.create_backup("scheduled_startup")

    def list_backups(self) -> list[dict]:
        results = []
        for path in sorted(self.backup_dir.glob("scholar_rsi_*.sqlite3"), key=lambda p: p.stat().st_mtime, reverse=True):
            manifest_path = path.with_suffix(path.suffix + ".json")
            manifest = {}
            if manifest_path.exists():
                try:
                    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError):
                    manifest = {}
            results.append({"path": str(path), "name": path.name, "manifest": manifest})
        return results

    def restore_backup(self, backup_path: str | Path, *, confirm: bool = False) -> dict:
        """Restore a managed backup. Explicit confirmation is mandatory.

        The current database is backed up first. Call only while the desktop
        application is closed so no other process is writing to the DB.
        """
        if not confirm:
            raise PermissionError("恢复操作会替换当前数据库，必须显式传入 confirm=True")
        source_path = Path(backup_path).expanduser().resolve()
        try:
            source_path.relative_to(self.backup_dir)
        except ValueError as exc:
            raise ValueError("只允许恢复 backup_dir 内由系统管理的备份文件") from exc
        if not source_path.is_file() or source_path.suffix != ".sqlite3":
            raise FileNotFoundError(source_path)
        manifest_path = source_path.with_suffix(source_path.suffix + ".json")
        if not manifest_path.is_file():
            raise ValueError("备份清单缺失，拒绝恢复")
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        actual_hash = self._sha256(source_path)
        if actual_hash != manifest.get("sha256"):
            raise ValueError("备份 SHA256 校验失败，拒绝恢复")
        check = sqlite3.connect(str(source_path))
        try:
            integrity = check.execute("PRAGMA integrity_check").fetchone()[0]
        finally:
            check.close()
        if integrity != "ok":
            raise ValueError(f"备份数据库完整性异常：{integrity}")

        pre_restore = self.create_backup("pre_restore_safety")
        temp_target = self.database.path.with_suffix(self.database.path.suffix + ".restore_tmp")
        temp_target.unlink(missing_ok=True)
        src = sqlite3.connect(str(source_path))
        dst = sqlite3.connect(str(temp_target))
        try:
            src.backup(dst)
            dst.commit()
        finally:
            dst.close()
            src.close()
        verify = sqlite3.connect(str(temp_target))
        try:
            restored_integrity = verify.execute("PRAGMA integrity_check").fetchone()[0]
        finally:
            verify.close()
        if restored_integrity != "ok":
            temp_target.unlink(missing_ok=True)
            raise RuntimeError("恢复副本完整性检查失败")
        self.database.checkpoint()
        for suffix in ("-wal", "-shm"):
            Path(str(self.database.path) + suffix).unlink(missing_ok=True)
        temp_target.replace(self.database.path)
        return {
            "restored_from": str(source_path),
            "restored_sha256": actual_hash,
            "integrity_check": restored_integrity,
            "pre_restore_safety_backup": pre_restore["path"],
        }
