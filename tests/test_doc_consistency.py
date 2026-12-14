"""Anti-hallucination consistency checks: verify README, SKILL.md, shortcuts doc, and code match 100%."""

from __future__ import annotations

import argparse
import re
from pathlib import Path

from onebrain.brain import OneBrain
from onebrain.cli import _build_parser
from onebrain.http_server import create_http_app
from onebrain.mcp_server import MCP_TOOLS

REPO_ROOT = Path(__file__).resolve().parents[1]


def _get_registered_cli_subcommands() -> set[str]:
    parser = _build_parser()
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            return set(action.choices.keys())
    return set()


def test_readme_cli_commands_exist_in_actual_cli() -> None:
    registered = _get_registered_cli_subcommands()
    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    referenced = set(re.findall(r"`onebrain\s+([a-z][a-z0-9_-]*)", readme))
    assert referenced, "Expected documented CLI commands in README.md"
    unknown = referenced - registered
    assert not unknown, f"Hallucinated CLI subcommands in README.md: {unknown}"


def test_skill_md_mcp_tools_match_actual_mcp_server() -> None:
    actual_tools = {str(t["name"]) for t in MCP_TOOLS}
    skill_text = (REPO_ROOT / "skills" / "onebrain" / "SKILL.md").read_text(encoding="utf-8")
    for tool_name in actual_tools:
        assert f"`{tool_name}`" in skill_text, f"MCP tool '{tool_name}' missing from SKILL.md"


def test_http_routes_match_documented_endpoints(tmp_path: Path) -> None:
    brain = OneBrain(tmp_path)
    brain.init_workspace()
    try:
        app = create_http_app(brain, auth_token="secret")
        actual_paths = {getattr(r, "path", "") for r in app.routes}
        assert {"/health", "/mcp", "/inbox"} <= actual_paths
        shortcuts = (REPO_ROOT / "docs" / "mobile-shortcuts.md").read_text(encoding="utf-8")
        assert "/inbox" in shortcuts
        assert "X-OneBrain-Loop-Guard" in shortcuts
    finally:
        brain.close()


def test_no_type_ignore_or_noqa_bypasses_in_src() -> None:
    src_dir = REPO_ROOT / "src" / "onebrain"
    for py_file in src_dir.rglob("*.py"):
        text = py_file.read_text(encoding="utf-8")
        assert "type: ignore" not in text, f"Found forbidden type: ignore in {py_file}"
        assert "# noqa" not in text, f"Found forbidden # noqa in {py_file}"
