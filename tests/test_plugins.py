"""Comprehensive tests for OneBrain's extensible plugin system (YAML zero-code + trusted Python + O(1) context budget)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from onebrain.brain import OneBrain, SecurityPolicyError
from onebrain.http_server import create_http_app
from onebrain.mcp_server import MCP_TOOLS, MCPDispatcher
from onebrain.plugins import PluginTrustError

READING_PLUGIN_YAML = """name: reading
domain: reading
title: 读书与技术笔记
category: life
icon: "📖"
description: 记录读过的书、核心摘录与评分
triggers: ["读书", "书评", "reading", "book"]
default_sensitivity: normal
memory_bridge: index_summary
view: metrics
fields:
  author:
    type: string
  rating:
    type: integer
    required: true
    min: 1
    max: 5
    metric: true
  takeaway:
    type: string
aggregations:
  - name: total_books
    op: count
  - name: avg_rating
    op: avg
    field: rating
  - name: latest_rating
    op: latest
    field: rating
"""


def test_builtin_yaml_plugins_health_and_study_plan_with_memory_bridge(tmp_path: Path) -> None:
    brain = OneBrain(tmp_path)
    brain.init_workspace()
    try:
        plugins = {p["domain"]: p for p in brain.list_plugins(include_schema=True)}
        assert {"meeting", "bill", "health", "study_plan"} <= set(plugins.keys())

        # Health plugin: defaults to private sensitivity, validates range, bridges summary to FTS5
        r1 = brain.record_add(
            domain="health",
            title="晨起体重记录",
            payload={"weight_kg": 72.4, "sleep_hours": 7.5, "note": "状态不错"},
            tags=["life"],
        )
        assert r1["sensitivity"] == "private"
        assert r1["metrics"]["weight_kg"] == 72.4
        assert r1.get("indexed_memory_id")

        brain.record_add(
            domain="health",
            title="次日体重记录",
            payload={"weight_kg": 71.6, "sleep_hours": 8.0},
            ts=r1["ts"] + 86400,
        )
        agg = brain.record_query(domain="health", max_sensitivity="private", aggregate=True)[
            "aggregation"
        ]
        assert agg["avg_weight_kg"] == 72.0
        assert agg["latest_weight_kg"] == 71.6
        assert agg["avg_sleep_hours"] == 7.75

        # Memory bridge makes structured health record discoverable via memory_search (respecting sensitivity!)
        assert brain.memory_search("晨起体重", max_sensitivity="normal") == []
        hits = brain.memory_search("晨起体重", max_sensitivity="private")
        assert any("72.4" in h["content"] for h in hits)

        # Health range validation rejects impossible weight
        with pytest.raises(ValueError):
            brain.record_add(domain="health", title="异常体重", payload={"weight_kg": 9999})

        # Study plan checklist_progress aggregation
        brain.record_add(
            domain="study_plan",
            title="AI Agent 进阶路线",
            payload={
                "goal": "写进简历",
                "steps": [
                    {"order": 1, "item": "hello-agents", "status": "done"},
                    {"order": 2, "item": "how-agentic", "status": "pending"},
                    {"order": 3, "item": "pagenter", "status": "pending"},
                    {"order": 4, "item": "RAG agent", "status": "done"},
                ],
            },
        )
        sp_agg = brain.record_query(domain="study_plan", aggregate=True)["aggregation"]
        assert sp_agg["checklist_progress"] == {"done": 2, "total": 4, "percent": 50.0}
    finally:
        brain.close()


def test_zero_code_user_plugin_hot_load_disable_and_delete_preserves_records(
    tmp_path: Path,
) -> None:
    brain = OneBrain(tmp_path)
    brain.init_workspace()
    try:
        created = brain.plugin_create(READING_PLUGIN_YAML)
        assert created["domain"] == "reading"
        assert created["source"] == "user"
        assert created["kind"] == "yaml"

        # Strict integer field validation rejects float or out-of-range
        with pytest.raises(ValueError):
            brain.record_add(domain="reading", title="DDIA", payload={"rating": 4.5})
        with pytest.raises(ValueError):
            brain.record_add(domain="reading", title="DDIA", payload={"rating": 9})

        brain.record_add(
            domain="reading",
            title="Designing Data-Intensive Applications",
            payload={"author": "Martin Kleppmann", "rating": 5, "takeaway": "复制与共识"},
            ts=1000.0,
        )
        brain.record_add(
            domain="reading",
            title="Database Internals",
            payload={"author": "Alex Petrov", "rating": 4, "takeaway": "B-Tree 与 LSM"},
            ts=2000.0,
        )
        q = brain.record_query(domain="reading", aggregate=True)
        assert q["aggregation"]["total_books"] == 2
        assert q["aggregation"]["avg_rating"] == 4.5
        assert q["aggregation"]["latest_rating"] == 4

        # Disable blocks writes and removes from bootstrap, while preserving read access
        brain.plugin_set_state("reading", enabled=False)
        with pytest.raises(SecurityPolicyError):
            brain.record_add(domain="reading", title="新书", payload={"rating": 5})
        assert "reading:" not in brain.get_bootstrap_context()["prompt"]
        assert len(brain.record_query(domain="reading")["records"]) == 2

        # Delete removes plugin directory while keeping historical records intact
        del_res = brain.plugin_delete("reading")
        assert del_res["deleted"] is True
        assert del_res["records_preserved"] is True
        assert len(brain.record_query(domain="reading")["records"]) == 2
    finally:
        brain.close()


def test_three_layer_context_anti_bloat_and_agent_policy_filtering(tmp_path: Path) -> None:
    brain = OneBrain(tmp_path, plugin_context_max_items=4, plugin_context_char_limit=360)
    brain.init_workspace()
    try:
        for idx in range(15):
            yml = f"""name: custom_{idx:02d}
domain: custom_{idx:02d}
title: 自定义场景 {idx:02d}
category: custom
description: 测试大量插件时冷启动上下文不膨胀的第 {idx:02d} 号插件
"""
            brain.plugin_create(yml)

        # Pin one specific plugin so it bubbles into the top 4
        brain.plugin_set_state("custom_14", pinned=True)

        snap = brain.get_bootstrap_context()
        prompt = snap["prompt"]
        assert "## ACTIVE_PLUGINS" in prompt
        assert "- custom_14:" in prompt
        assert "more plugins; call plugin_list(query=" in prompt
        # Count bullet items inside ACTIVE_PLUGINS section
        section = prompt.split("## ACTIVE_PLUGINS\n", 1)[1]
        bullets = [ln for ln in section.splitlines() if ln.startswith("- ")]
        assert len(bullets) <= 4

        # Agent policy filtering hides blocked domains from that agent's bootstrap context & plugin_list
        brain.agent_policy_set("codex", blocked_domains=["bill", "health", "custom_14"])
        codex_snap = brain.get_bootstrap_context(agent_id="codex")
        assert "- custom_14:" not in codex_snap["prompt"]
        assert "- bill:" not in codex_snap["prompt"]
        assert "- health:" not in codex_snap["prompt"]

        codex_list = brain.list_plugins(query="bill", agent_id="codex")
        assert codex_list == []
    finally:
        brain.close()


def test_trusted_python_plugin_gate_and_fixed_mcp_tool_count(tmp_path: Path) -> None:
    brain = OneBrain(tmp_path)
    brain.init_workspace()
    try:
        # Install user plugin with both plugin.yaml and plugin.py
        pdir = tmp_path / "plugins" / "habit"
        pdir.mkdir(parents=True, exist_ok=True)
        (pdir / "plugin.yaml").write_text(
            """name: habit
domain: habit
title: 习惯打卡
category: life
description: 带自定义 Python 动作的习惯打卡插件
fields:
  streak:
    type: integer
    min: 0
""",
            encoding="utf-8",
        )
        (pdir / "plugin.py").write_text(
            """def validate(payload, metrics):
    payload = dict(payload)
    metrics = dict(metrics)
    metrics["doubled"] = int(payload.get("streak", 0)) * 2
    return payload, metrics

def aggregate(rows):
    return {"total_habits": len(rows), "max_streak": max((r["payload"].get("streak", 0) for r in rows), default=0)}

def _boost(args, brain):
    \"\"\"Compute boosted streak score.\"\"\"
    return {"boosted": int(args.get("base", 1)) * 10}

ACTIONS = {"boost": _boost}
""",
            encoding="utf-8",
        )

        # Untrusted user plugin.py MUST be blocked before trust approval
        with pytest.raises(PluginTrustError):
            brain.record_add(domain="habit", title="早起", payload={"streak": 5})
        with pytest.raises(PluginTrustError):
            brain.plugin_run_action(domain="habit", action="boost", args={"base": 3})

        # Explicitly trust the plugin
        trusted = brain.plugin_set_state("habit", trusted=True)
        assert trusted["trusted"] is True
        assert "boost" in trusted["actions"]

        rec = brain.record_add(domain="habit", title="早起", payload={"streak": 5})
        assert rec["metrics"]["doubled"] == 10
        assert brain.record_query(domain="habit", aggregate=True)["aggregation"]["max_streak"] == 5

        # MCP dispatcher keeps fixed tool count & exposes plugin_list + plugin_action
        disp = MCPDispatcher(brain)
        tools_resp = disp.handle_request({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        assert tools_resp is not None
        tools = tools_resp["result"]["tools"]
        assert len(tools) == len(MCP_TOOLS) == 14

        list_resp = disp.handle_request(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {"name": "plugin_list", "arguments": {"domain": "habit"}},
            }
        )
        assert list_resp is not None
        listed = json.loads(list_resp["result"]["content"][0]["text"])
        assert len(listed) == 1 and listed[0]["domain"] == "habit"

        act_resp = disp.handle_request(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {
                    "name": "plugin_action",
                    "arguments": {"domain": "habit", "action": "boost", "args": {"base": 4}},
                },
            }
        )
        assert act_resp is not None
        act_out = json.loads(act_resp["result"]["content"][0]["text"])
        assert act_out["result"]["boosted"] == 40
    finally:
        brain.close()


def test_http_dashboard_plugin_api_and_cli_roundtrip(tmp_path: Path) -> None:
    brain = OneBrain(tmp_path)
    brain.init_workspace()
    try:
        app = create_http_app(brain, auth_token="secret-tok")
        client = TestClient(app)
        headers = {"Authorization": "Bearer secret-tok"}

        r_create = client.post("/api/plugins", json={"yaml": READING_PLUGIN_YAML}, headers=headers)
        assert r_create.status_code == 200
        assert r_create.json()["domain"] == "reading"

        r_put = client.put("/api/plugins/reading", json={"pinned": True}, headers=headers)
        assert r_put.status_code == 200
        assert r_put.json()["pinned"] is True

        r_ov = client.get("/api/overview", headers=headers)
        assert r_ov.status_code == 200
        ov = r_ov.json()
        assert any(p["domain"] == "reading" and p["pinned"] for p in ov["plugins"])

        r_del = client.delete("/api/plugins/reading", headers=headers)
        assert r_del.status_code == 200
        assert r_del.json()["deleted"] is True
    finally:
        brain.close()

    # CLI roundtrip
    yaml_file = tmp_path / "reading.yaml"
    yaml_file.write_text(READING_PLUGIN_YAML, encoding="utf-8")
    for argv in (
        ["plugin", "create", "--file", str(yaml_file)],
        ["plugin", "list", "--query", "读书"],
        ["plugin", "disable", "reading"],
        ["plugin", "enable", "reading"],
        ["plugin", "remove", "reading"],
    ):
        proc = subprocess.run(
            [sys.executable, "-m", "onebrain.cli", *argv, "--home", str(tmp_path)],
            check=True,
            capture_output=True,
            text=True,
        )
        assert proc.returncode == 0
