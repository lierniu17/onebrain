"""Contract 8: Consistent SQLite VACUUM INTO hot backup under concurrent writes & clean restore."""

from __future__ import annotations

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from onebrain.brain import OneBrain


def test_hot_backup_under_concurrent_writes_and_restore(tmp_path: Path) -> None:
    src_home = tmp_path / "src_brain"
    backup_dir = tmp_path / "backup_out"
    brain = OneBrain(src_home)
    brain.init_workspace()
    try:
        brain.memory_add("核心备份验证记忆：杭州西湖徒步路线", tags=["life", "travel"])
        brain.record_add(
            domain="bill",
            title="徒步补给",
            payload={"amount_cents": 6800, "currency": "CNY", "tx_type": "expense"},
        )
        brain.store_attachment(b"backup-attachment-payload", mime_type="text/plain")

        def concurrent_writer() -> None:
            for i in range(15):
                brain.memory_add(f"并发热备份写入测试 {i}", tags=["work"])

        with ThreadPoolExecutor(max_workers=2) as pool:
            fut = pool.submit(concurrent_writer)
            b_res = brain.backup(backup_dir)
            fut.result()

        assert b_res["integrity_ok"] is True
        backup_db = backup_dir / "brain.sqlite"
        assert backup_db.is_file()
        assert (backup_dir / "PROFILE.md").is_file()
        assert (backup_dir / "MEMORY.md").is_file()

        conn = sqlite3.connect(backup_db)
        try:
            check = conn.execute("PRAGMA integrity_check;").fetchone()[0]
            assert check == "ok"
        finally:
            conn.close()

        # Restore into a fresh OneBrain instance pointed at backup_dir
        restored = OneBrain(backup_dir)
        try:
            hits = restored.memory_search("西湖徒步")
            assert len(hits) == 1
            bills = restored.record_query(domain="bill", aggregate=True)
            assert bills["aggregation"]["net_expense_cents"] == 6800
        finally:
            restored.close()
    finally:
        brain.close()
