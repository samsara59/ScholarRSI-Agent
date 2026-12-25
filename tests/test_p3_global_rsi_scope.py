"""Regression tests for default-Inbox global P3/P9 read scope."""
from __future__ import annotations

import sqlite3
import unittest
from contextlib import contextmanager
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from scholar_rsi.services.annotation_intake_service import AnnotationIntakeService


class FakeDatabase:
    def __init__(self, conn):
        self.conn = conn

    @contextmanager
    def read(self):
        yield self.conn


class GlobalP3RSIScopeTests(unittest.TestCase):
    def setUp(self):
        self.conn = sqlite3.connect(":memory:")
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("""CREATE TABLE annotation_intake_queue (
            id TEXT, project_id TEXT, source_id TEXT, parse_run_id TEXT,
            p3_annotation_id TEXT, source_title TEXT, source_sha256 TEXT,
            comment_text TEXT, quoted_text TEXT, raw_json TEXT,
            anchor_context TEXT, anchor_confidence REAL, page_number INTEGER,
            status TEXT, quality_status TEXT, created_at TEXT
        )""")
        self.conn.executemany(
            """INSERT INTO annotation_intake_queue
            (id,project_id,source_id,parse_run_id,p3_annotation_id,source_title,
             source_sha256,comment_text,quoted_text,raw_json,anchor_context,
             anchor_confidence,page_number,status,quality_status,created_at)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            [
                ("a1", "paper-A", "s-A", "r-A", "p3-A", "A.pdf", "sha-A",
                 "Improve the method explanation", "The method uses a temporal prior.",
                 '{"category":"METHODOLOGY"}', "method paragraph", 0.91, 3,
                 "PENDING", "AUTO_READY", "2026-11-01"),
                ("a2", "paper-B", "s-B", "r-B", "p3-B", "B.pdf", "sha-B",
                 "Clarify the experimental comparison", "We compare three baselines.",
                 '{"category":"EXPERIMENT"}', "experiment paragraph", 0.88, 5,
                 "PENDING", "AUTO_READY", "2026-11-02"),
                ("a3", "paper-B", "s-B", "r-B", "p3-C", "B.pdf", "sha-B",
                 "Short", "quote", "{}", "", 0.2, 5,
                 "PENDING", "NEEDS_REPAIR", "2026-11-03"),
            ],
        )
        self.db = FakeDatabase(self.conn)
        self.intake = AnnotationIntakeService.__new__(AnnotationIntakeService)
        self.intake.db = self.db

    def tearDown(self):
        self.conn.close()

    def test_global_pool_preserves_each_original_project(self):
        rows = self.intake.list_auto_rsi_cases(
            "default-inbox", include_all_projects=True
        )
        self.assertEqual({row["project_id"] for row in rows}, {"paper-A", "paper-B"})
        self.assertEqual(len(rows), 2)
        self.assertTrue(all(row["evidence_kind"] == "AUTO_EXTRACTED_P3" for row in rows))

    def test_named_project_remains_scoped(self):
        rows = self.intake.list_auto_rsi_cases("paper-B")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["project_id"], "paper-B")

if __name__ == "__main__":
    unittest.main(verbosity=2)
