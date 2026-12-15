"""End-to-end tests for the Visual Memory Dashboard UI and authenticated /api/* endpoints."""

from __future__ import annotations

from pathlib import Path

from starlette.testclient import TestClient

from onebrain.brain import OneBrain
from onebrain.http_server import create_http_app


def test_dashboard_html_no_leak_and_authenticated_api_flow(tmp_path: Path) -> None:
    brain = OneBrain(tmp_path)
    brain.init_workspace()
    try:
        brain.memory_add("绝密隐私测试词_DASH_SECRET_99", tags=["life"], sensitivity="private")
        staged = brain.action_propose(
            action_type="send_email",
            payload={"to": "test@example.com", "subject": "hi"},
            reason="dashboard approval test",
        )
        brain.session_configure("sess-ui", mode="full", max_sensitivity="normal")

        token = "dash-secret-token"
        client = TestClient(create_http_app(brain, auth_token=token))

        # 1. GET / serves HTML shell without leaking any private memory data
        r_html = client.get("/")
        assert r_html.status_code == 200
        assert "OneBrain" in r_html.text
        assert "DASH_SECRET_99" not in r_html.text

        # 2. All /api/* endpoints reject missing/wrong Bearer token with 401
        assert client.get("/api/overview").status_code == 401
        assert client.get("/api/memories").status_code == 401
        assert client.post("/api/memories", json={"content": "x"}).status_code == 401
        assert client.post("/api/consolidate").status_code == 401

        headers = {"Authorization": f"Bearer {token}"}

        # 3. Overview returns stats, core files, memories, pending, sessions
        r_ov = client.get("/api/overview", headers=headers)
        assert r_ov.status_code == 200
        ov = r_ov.json()
        assert ov["stats"]["total_memories"] == 1
        assert ov["stats"]["pending_edits"] == 1
        assert len(ov["core_files"]) == 4

        # 4. Add & FTS5 search & forget via /api/memories
        r_add = client.post(
            "/api/memories",
            headers=headers,
            json={
                "content": "面板新增记忆：周六去爬山",
                "tags": ["life", "outdoor"],
                "sensitivity": "normal",
            },
        )
        assert r_add.status_code == 200
        new_id = r_add.json()["id"]

        r_search = client.get(
            "/api/memories", params={"q": "爬山", "tag": "outdoor"}, headers=headers
        )
        assert r_search.status_code == 200
        assert any(m["id"] == new_id for m in r_search.json())

        r_del = client.delete(f"/api/memories/{new_id}", headers=headers)
        assert r_del.status_code == 200
        assert new_id in r_del.json()["deleted_entries"]

        # 5. Approve pending action & toggle session via API
        r_app = client.post(f"/api/pending/{staged['id']}/approve", headers=headers)
        assert r_app.status_code == 200
        assert r_app.json()["status"] == "approved"

        r_tog = client.post("/api/sessions/sess-ui/toggle", headers=headers, json={"paused": True})
        assert r_tog.status_code == 200
        assert r_tog.json()["paused"] is True

        # 6. Per-agent permission controls via /api/agents + real MCP enforcement
        assert client.get("/api/agents").status_code == 401
        r_ag1 = client.post(
            "/api/agents",
            headers=headers,
            json={
                "agent_id": "kimi",
                "can_write_memory": False,
                "blocked_domains": ["meeting"],
                "max_sensitivity": "normal",
            },
        )
        assert r_ag1.status_code == 200

        # kimi blocked from writing memory via /mcp
        kimi_headers = {**headers, "X-OneBrain-Agent": "kimi"}
        r_mem_deny = client.post(
            "/mcp",
            headers=kimi_headers,
            json={
                "jsonrpc": "2.0",
                "id": 10,
                "method": "tools/call",
                "params": {"name": "memory_add", "arguments": {"content": "不应写入"}},
            },
        )
        assert "error" in r_mem_deny.json()

        # kimi blocked from adding meeting record, but allowed to add bill record
        r_meet_deny = client.post(
            "/mcp",
            headers=kimi_headers,
            json={
                "jsonrpc": "2.0",
                "id": 11,
                "method": "tools/call",
                "params": {
                    "name": "record_add",
                    "arguments": {"domain": "meeting", "title": "不应写入会议"},
                },
            },
        )
        assert "error" in r_meet_deny.json()

        r_bill_ok = client.post(
            "/mcp",
            headers=kimi_headers,
            json={
                "jsonrpc": "2.0",
                "id": 12,
                "method": "tools/call",
                "params": {
                    "name": "record_add",
                    "arguments": {
                        "domain": "bill",
                        "title": "允许记账",
                        "payload": {"amount_cents": 1500, "tx_type": "expense"},
                    },
                },
            },
        )
        assert "result" in r_bill_ok.json()

        # Re-enabling meeting + memory via PUT /api/agents/kimi lets it succeed
        r_upd = client.put(
            "/api/agents/kimi",
            headers=headers,
            json={"can_write_memory": True, "blocked_domains": []},
        )
        assert r_upd.status_code == 200
        r_meet_ok = client.post(
            "/mcp",
            headers=kimi_headers,
            json={
                "jsonrpc": "2.0",
                "id": 13,
                "method": "tools/call",
                "params": {
                    "name": "record_add",
                    "arguments": {"domain": "meeting", "title": "允许写入会议"},
                },
            },
        )
        assert "result" in r_meet_ok.json()
    finally:
        brain.close()
