"""Contract 1: Unified storage, SQLite WAL concurrency, and content-addressed attachments."""

from __future__ import annotations

import hashlib
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from onebrain.brain import OneBrain


def test_workspace_files_and_sqlite_wal_schema(tmp_path: Path) -> None:
    brain = OneBrain(tmp_path)
    brain.init_workspace()
    try:
        for fname in ("PROFILE.md", "MEMORY.md", "RULES.md", "DREAMS.md"):
            assert (tmp_path / fname).is_file(), f"Missing {fname}"
        assert (tmp_path / "daily").is_dir()
        assert (tmp_path / "attachments").is_dir()

        db_path = tmp_path / "brain.sqlite"
        assert db_path.is_file()

        conn = sqlite3.connect(db_path)
        try:
            mode = conn.execute("PRAGMA journal_mode;").fetchone()[0]
            assert str(mode).lower() == "wal"

            tables = {
                row[0]
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type IN ('table', 'view');"
                ).fetchall()
            }
            expected = {
                "memory_entries",
                "fts_index",
                "standing_intents",
                "records",
                "inbox_items",
                "pending_edits",
                "preimages",
                "session_states",
                "audit_logs",
                "attachments_meta",
            }
            missing = expected - tables
            assert not missing, f"Missing SQLite tables: {missing}"
        finally:
            conn.close()
    finally:
        brain.close()


def test_attachments_content_addressed_and_not_blob_in_sqlite(tmp_path: Path) -> None:
    brain = OneBrain(tmp_path)
    brain.init_workspace()
    try:
        payload = b"%PDF-1.7-fake-medical-report-" + (b"A" * 16384)
        expected_sha = hashlib.sha256(payload).hexdigest()

        r1 = brain.store_attachment(payload, mime_type="application/pdf")
        r2 = brain.store_attachment(payload, mime_type="application/pdf")

        assert r1["sha256"] == expected_sha
        assert r2["sha256"] == expected_sha
        assert r1["rel_path"] == r2["rel_path"]
        assert r1["rel_path"].startswith("attachments/")
        assert (tmp_path / r1["rel_path"]).read_bytes() == payload

        # Ensure the raw 16KB binary payload was NOT stuffed as a BLOB into brain.sqlite
        db_bytes = (tmp_path / "brain.sqlite").read_bytes()
        assert b"A" * 4096 not in db_bytes
    finally:
        brain.close()


def test_concurrent_wal_writes_succeed_without_lock_errors(tmp_path: Path) -> None:
    brain = OneBrain(tmp_path)
    brain.init_workspace()
    try:

        def worker(idx: int) -> str:
            res = brain.memory_add(
                f"并发写入条目编号 {idx}：今天完成接口测试", tags=["work", f"w{idx}"]
            )
            return str(res["id"])

        with ThreadPoolExecutor(max_workers=8) as pool:
            ids = list(pool.map(worker, range(32)))

        assert len(set(ids)) == 32
        conn = sqlite3.connect(tmp_path / "brain.sqlite")
        try:
            count = conn.execute("SELECT COUNT(*) FROM memory_entries;").fetchone()[0]
            assert count == 32
        finally:
            conn.close()
    finally:
        brain.close()
