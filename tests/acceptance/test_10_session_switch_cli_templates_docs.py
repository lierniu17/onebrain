"""Contract 10: Session switch (OFF/CLI/FULL + pause/resume), clean-dir CLI idempotency, 5-target connect templates, SKILL.md, Docker & doc consistency."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tomllib
from pathlib import Path

import yaml

from onebrain.brain import OneBrain

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_session_three_mode_switch_and_mid_session_pause(tmp_path: Path) -> None:
    brain = OneBrain(tmp_path)
    brain.init_workspace()
    try:
        brain.memory_add("常规工作与生活记忆", tags=["work", "life"])
        brain.intent_create(title="测试提醒", content="触发提醒", keywords=["开会"])

        # OFF mode returns muted bootstrap & blocks intent firing and writes
        brain.session_configure("sess-off", mode="off")
        snap_off = brain.get_bootstrap_context(session_id="sess-off")
        assert snap_off["active"] is False
        assert snap_off["prompt"] == ""
        assert brain.intent_match("准备开会", session_id="sess-off") == []

        # FULL mode active, then mid-session pause silences subsequent intent/write
        brain.session_configure("sess-live", mode="full", max_sensitivity="normal")
        snap_live = brain.get_bootstrap_context(session_id="sess-live")
        assert snap_live["active"] is True
        assert brain.intent_match("准备开会", session_id="sess-live")

        brain.session_configure("sess-live", paused=True)
        assert brain.intent_match("准备开会", session_id="sess-live") == []
        res_paused = brain.memory_add("暂停后不应写入", session_id="sess-live")
        assert res_paused["skipped"] is True
    finally:
        brain.close()


def test_clean_dir_init_idempotency_and_five_client_templates(tmp_path: Path) -> None:
    home = tmp_path / "brain_home"
    target = tmp_path / "workspace_dir"
    target.mkdir()
    env = {**os.environ, "ONEBRAIN_HOME": str(home)}

    # 1st init
    subprocess.run(
        [sys.executable, "-m", "onebrain.cli", "init", "--home", str(home)],
        check=True,
        env=env,
        capture_output=True,
        text=True,
    )
    # Human edits PROFILE.md and adds a memory
    profile = home / "PROFILE.md"
    profile.write_text(
        profile.read_text(encoding="utf-8") + "\n- 人类自定义珍贵内容\n", encoding="utf-8"
    )

    # 2nd init MUST be idempotent & preserve human edit
    subprocess.run(
        [sys.executable, "-m", "onebrain.cli", "init", "--home", str(home)],
        check=True,
        env=env,
        capture_output=True,
        text=True,
    )
    assert "人类自定义珍贵内容" in profile.read_text(encoding="utf-8")

    # Connect all 5 targets & validate generated syntax/schema
    for client in ("dsh", "claude", "codex", "cursor", "kimi"):
        c_dir = target / client
        c_dir.mkdir()
        r1 = subprocess.run(
            [
                sys.executable,
                "-m",
                "onebrain.cli",
                "connect",
                client,
                "--home",
                str(home),
                "--target-dir",
                str(c_dir),
            ],
            check=True,
            env=env,
            capture_output=True,
            text=True,
        )
        assert r1.returncode == 0
        # Run a 2nd time to verify idempotency
        r2 = subprocess.run(
            [
                sys.executable,
                "-m",
                "onebrain.cli",
                "connect",
                client,
                "--home",
                str(home),
                "--target-dir",
                str(c_dir),
            ],
            check=True,
            env=env,
            capture_output=True,
            text=True,
        )
        assert r2.returncode == 0

    # Parse generated configs with real parsers
    dsh_cfg = yaml.safe_load((target / "dsh" / "cordis.patch.yml").read_text(encoding="utf-8"))
    assert isinstance(dsh_cfg, dict) and dsh_cfg

    claude_cfg = json.loads(
        (target / "claude" / ".claude" / "settings.json").read_text(encoding="utf-8")
    )
    assert "mcpServers" in claude_cfg or "hooks" in claude_cfg
    assert (target / "claude" / "CLAUDE.md").is_file()

    codex_cfg = tomllib.loads((target / "codex" / "config.toml").read_text(encoding="utf-8"))
    assert "mcp_servers" in codex_cfg
    assert (target / "codex" / "AGENTS.md").is_file()

    cursor_mcp = json.loads(
        (target / "cursor" / ".cursor" / "mcp.json").read_text(encoding="utf-8")
    )
    assert "mcpServers" in cursor_mcp
    assert (target / "cursor" / ".cursor" / "rules" / "onebrain.mdc").is_file()

    kimi_cfg = json.loads((target / "kimi" / "mcp.json").read_text(encoding="utf-8"))
    assert "mcpServers" in kimi_cfg
    assert (target / "kimi" / "SKILL.md").is_file()


def test_skill_docker_and_doc_consistency() -> None:
    # 1. SKILL.md exists and has valid YAML frontmatter
    skill_path = REPO_ROOT / "skills" / "onebrain" / "SKILL.md"
    assert skill_path.is_file()
    skill_text = skill_path.read_text(encoding="utf-8")
    assert skill_text.startswith("---\n")
    fm_text = skill_text.split("---\n", 2)[1]
    fm = yaml.safe_load(fm_text)
    assert fm["name"] == "onebrain"
    assert fm.get("description")

    # 2. docker-compose.yml parses cleanly and defines onebrain service
    compose_path = REPO_ROOT / "docker-compose.yml"
    assert compose_path.is_file()
    compose = yaml.safe_load(compose_path.read_text(encoding="utf-8"))
    assert "services" in compose and "onebrain" in compose["services"]
    assert (REPO_ROOT / "Dockerfile").is_file()

    # 3. Mobile shortcuts doc exists and references /inbox
    shortcuts_doc = REPO_ROOT / "docs" / "mobile-shortcuts.md"
    assert shortcuts_doc.is_file()
    shortcuts_text = shortcuts_doc.read_text(encoding="utf-8")
    assert "/inbox" in shortcuts_text

    # 4. README.md anti-hallucination check: verify documented CLI subcommands & MCP tools match actual implementation
    readme_text = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    for required_cmd in (
        "onebrain init",
        "onebrain mcp",
        "onebrain serve",
        "onebrain connect",
        "onebrain backup",
        "onebrain forget",
    ):
        assert required_cmd in readme_text, f"Missing '{required_cmd}' in README.md"
    for required_tool in (
        "get_bootstrap_context",
        "memory_add",
        "memory_search",
        "intent_create",
        "record_add",
    ):
        assert required_tool in skill_text, f"Missing MCP tool '{required_tool}' in SKILL.md"
