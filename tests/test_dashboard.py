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
    finally:
        brain.close()
