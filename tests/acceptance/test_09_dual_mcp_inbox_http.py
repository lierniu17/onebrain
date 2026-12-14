"""Contract 9: Real stdio MCP subprocess, real Streamable HTTP MCP with Bearer 401 auth, non-loopback bind guard, and POST /inbox."""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _stdio_rpc(proc: subprocess.Popen[str], payload: dict[str, object]) -> dict[str, object]:
    assert proc.stdin is not None and proc.stdout is not None
    proc.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
    proc.stdin.flush()
    line = proc.stdout.readline()
    assert line, "MCP stdio process returned EOF"
    return json.loads(line)


def test_real_stdio_mcp_subprocess_and_disk_persistence_across_restart(tmp_path: Path) -> None:
    env = {**os.environ, "ONEBRAIN_HOME": str(tmp_path)}
    subprocess.run(
        [sys.executable, "-m", "onebrain.cli", "init", "--home", str(tmp_path)],
        check=True,
        env=env,
        capture_output=True,
        text=True,
    )

    # 1st MCP process: initialize -> tools/list -> tools/call(memory_add)
    p1 = subprocess.Popen(
        [sys.executable, "-m", "onebrain.cli", "mcp", "--home", str(tmp_path)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=env,
    )
    try:
        init_res = _stdio_rpc(
            p1,
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-03-26",
                    "capabilities": {},
                    "clientInfo": {"name": "test", "version": "0.1"},
                },
            },
        )
        assert "result" in init_res

        tools_res = _stdio_rpc(
            p1, {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}
        )
        tool_names = {t["name"] for t in tools_res["result"]["tools"]}
        assert {
            "get_bootstrap_context",
            "memory_add",
            "memory_search",
            "intent_create",
            "record_add",
        } <= tool_names

        add_res = _stdio_rpc(
            p1,
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {
                    "name": "memory_add",
                    "arguments": {
                        "content": "跨重启持久化验证：记住买冰美式不加糖",
                        "tags": ["life"],
                    },
                },
            },
        )
        assert "result" in add_res
    finally:
        p1.terminate()
        p1.wait(timeout=5)

    # 2nd MCP process: verify state persisted on disk
    p2 = subprocess.Popen(
        [sys.executable, "-m", "onebrain.cli", "mcp", "--home", str(tmp_path)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=env,
    )
    try:
        _stdio_rpc(
            p2,
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-03-26",
                    "capabilities": {},
                    "clientInfo": {"name": "test2", "version": "0.1"},
                },
            },
        )
        search_res = _stdio_rpc(
            p2,
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {"name": "memory_search", "arguments": {"query": "冰美式"}},
            },
        )
        text_body = json.dumps(search_res["result"], ensure_ascii=False)
        assert "冰美式不加糖" in text_body
    finally:
        p2.terminate()
        p2.wait(timeout=5)


def test_real_streamable_http_mcp_auth_bind_guard_and_inbox(tmp_path: Path) -> None:
    env = {**os.environ, "ONEBRAIN_HOME": str(tmp_path)}
    env.pop("ONEBRAIN_AUTH_TOKEN", None)
    subprocess.run(
        [sys.executable, "-m", "onebrain.cli", "init", "--home", str(tmp_path)],
        check=True,
        env=env,
        capture_output=True,
        text=True,
    )

    # Refuses non-loopback bind without auth token
    bad_bind = subprocess.run(
        [
            sys.executable,
            "-m",
            "onebrain.cli",
            "serve",
            "--home",
            str(tmp_path),
            "--host",
            "0.0.0.0",
            "--port",
            str(_free_port()),
        ],
        env=env,
        capture_output=True,
        text=True,
    )
    assert bad_bind.returncode != 0

    port = _free_port()
    token = "test-secret-bearer-token-999"
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "onebrain.cli",
            "serve",
            "--home",
            str(tmp_path),
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--token",
            token,
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=env,
    )
    base_url = f"http://127.0.0.1:{port}"
    try:
        # Wait for server readiness
        for _ in range(40):
            try:
                r = httpx.get(f"{base_url}/health", timeout=0.5)
                if r.status_code == 200:
                    break
            except Exception:
                time.sleep(0.1)
        else:
            raise AssertionError(
                f"HTTP server failed to start: {proc.stderr.read() if proc.stderr else ''}"
            )

        # Missing & wrong token MUST return 401
        assert (
            httpx.post(
                f"{base_url}/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
            ).status_code
            == 401
        )
        assert (
            httpx.post(
                f"{base_url}/mcp",
                headers={"Authorization": "Bearer wrong-token"},
                json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
            ).status_code
            == 401
        )
        assert httpx.post(f"{base_url}/inbox", json={"content": "hello"}).status_code == 401

        auth_headers = {"Authorization": f"Bearer {token}"}

        # Valid Streamable HTTP MCP round-trip
        r_init = httpx.post(
            f"{base_url}/mcp",
            headers=auth_headers,
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-03-26",
                    "capabilities": {},
                    "clientInfo": {"name": "kimi", "version": "1.0"},
                },
            },
        )
        assert r_init.status_code == 200
        assert "result" in r_init.json()

        r_call = httpx.post(
            f"{base_url}/mcp",
            headers=auth_headers,
            json={
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {
                    "name": "memory_add",
                    "arguments": {"content": "通过 Remote MCP 写入的一条云端记忆"},
                },
            },
        )
        assert r_call.status_code == 200
        assert "result" in r_call.json()

        # POST /inbox: secret redaction + idempotency
        secret_msg = "截图里的临时密钥 sk-1234567890abcdef1234567890abcdef 需要打码"
        in1 = httpx.post(
            f"{base_url}/inbox",
            headers=auth_headers,
            json={"content": secret_msg, "idempotency_key": "idem-001", "channel": "ios_shortcut"},
        )
        assert in1.status_code == 200
        body1 = in1.json()
        assert "sk-1234567890abcdef1234567890abcdef" not in body1["scrubbed_content"]
        assert "[REDACTED]" in body1["scrubbed_content"]

        # Duplicate idempotency_key returns same id without duplicate row
        in2 = httpx.post(
            f"{base_url}/inbox",
            headers=auth_headers,
            json={"content": secret_msg, "idempotency_key": "idem-001", "channel": "ios_shortcut"},
        )
        assert in2.status_code == 200
        assert in2.json()["id"] == body1["id"]
        assert in2.json()["deduplicated"] is True

        # Multipart attachment upload
        mp = httpx.post(
            f"{base_url}/inbox",
            headers=auth_headers,
            data={
                "content": "豆包截屏上传",
                "channel": "doubao_backtap",
                "idempotency_key": "mp-001",
            },
            files={"file": ("shot.png", b"\x89PNG\r\n\x1a\nFAKE_PNG_DATA", "image/png")},
        )
        assert mp.status_code == 200
        assert mp.json()["attachment_sha256"]
    finally:
        proc.terminate()
        proc.wait(timeout=5)
