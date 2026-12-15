"""Clean-directory end-to-end CLI smoke tests covering all OneBrain commands."""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path


def _run_cli(home: Path, *args: str) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "ONEBRAIN_HOME": str(home)}
    return subprocess.run(
        [sys.executable, "-m", "onebrain.cli", *args, "--home", str(home)],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )


def test_full_cli_lifecycle_in_clean_temp_dir(tmp_path: Path) -> None:
    home = tmp_path / "clean_brain"
    backup_dir = tmp_path / "clean_backup"

    init_out = json.loads(_run_cli(home, "init").stdout)
    assert Path(init_out["home"]) == home.resolve()

    # Memory add & search
    mem = json.loads(
        _run_cli(
            home, "memory", "add", "端到端 CLI 验证记忆：买猫砂", "--tags", "life", "pet"
        ).stdout
    )
    assert mem["id"].startswith("mem_")
    hits = json.loads(_run_cli(home, "search", "猫砂").stdout)
    assert any(h["id"] == mem["id"] for h in hits)

    # Bill & custom record add
    bill = json.loads(
        _run_cli(
            home,
            "bill",
            "add",
            "--amount-cents",
            "4500",
            "--title",
            "宠物店猫砂",
            "--category",
            "宠物",
        ).stdout
    )
    assert bill["payload"]["amount_cents"] == 4500

    rec = json.loads(
        _run_cli(
            home,
            "record",
            "add",
            "--domain",
            "habit",
            "--title",
            "早睡打卡",
            "--payload",
            '{"hours": 8}',
        ).stdout
    )
    assert rec["domain"] == "habit"

    # Packs list
    packs = json.loads(_run_cli(home, "pack", "list").stdout)
    assert {"meeting", "bill"} <= {p["name"] for p in packs}

    # Session switch & pause/resume & bootstrap
    _run_cli(home, "session", "s-cli", "--mode", "full", "--max-sensitivity", "normal")
    boot_active = _run_cli(home, "bootstrap", "--session-id", "s-cli").stdout
    assert "ONE_BRAIN_FROZEN_SNAPSHOT" in boot_active

    _run_cli(home, "pause", "s-cli")
    boot_paused = _run_cli(home, "bootstrap", "--session-id", "s-cli").stdout
    assert boot_paused.strip() == ""

    _run_cli(home, "resume", "s-cli")
    boot_resumed = _run_cli(home, "bootstrap", "--session-id", "s-cli").stdout
    assert "ONE_BRAIN_FROZEN_SNAPSHOT" in boot_resumed

    # Pure-kernel consolidate & pending list
    cons = json.loads(_run_cli(home, "consolidate").stdout)
    assert cons["mode"] == "pure_kernel"
    pending = json.loads(_run_cli(home, "pending", "list").stdout)
    assert isinstance(pending, list)

    # Hot backup & integrity check
    bak = json.loads(_run_cli(home, "backup", "--out", str(backup_dir)).stdout)
    assert bak["integrity_ok"] is True
    conn = sqlite3.connect(backup_dir / "brain.sqlite")
    try:
        assert conn.execute("PRAGMA integrity_check;").fetchone()[0] == "ok"
    finally:
        conn.close()

    # Cascading forget via CLI
    fg = json.loads(_run_cli(home, "forget", "--entry-id", mem["id"]).stdout)
    assert mem["id"] in fg["deleted_entries"]
    assert json.loads(_run_cli(home, "search", "猫砂").stdout) == []

    # Antigravity & universal generic connectors
    agy_dir = tmp_path / "agy_cfg"
    _run_cli(home, "connect", "antigravity", "--target-dir", str(agy_dir))
    agy_mcp = json.loads((agy_dir / "mcp_config.json").read_text(encoding="utf-8"))
    assert "onebrain" in agy_mcp["mcpServers"]
    assert (agy_dir / "skills" / "onebrain" / "SKILL.md").is_file()

    gen_dir = tmp_path / "generic_bundle"
    _run_cli(home, "connect", "generic", "--target-dir", str(gen_dir))
    gen_mcp = json.loads((gen_dir / "mcp.json").read_text(encoding="utf-8"))
    assert "onebrain" in gen_mcp["mcpServers"]
    assert (gen_dir / "skills" / "onebrain" / "SKILL.md").is_file()
    assert (gen_dir / "AGENTS.md").is_file()
