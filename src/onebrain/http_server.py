"""Streamable HTTP Remote MCP + Universal Inbox REST + Visual Memory Dashboard server."""

from __future__ import annotations

import hmac
import json
from typing import Any

import uvicorn
from starlette.applications import Starlette
from starlette.datastructures import UploadFile
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, Response
from starlette.routing import Route

from onebrain.brain import OneBrain, SecurityPolicyError
from onebrain.dashboard import DASHBOARD_HTML
from onebrain.mcp_server import MCPDispatcher
from onebrain.security import is_loopback_host


def _verify_bearer(request: Request, expected_token: str | None) -> bool:
    if not expected_token:
        return True
    auth = request.headers.get("authorization", "")
    if not auth.lower().startswith("bearer "):
        return False
    provided = auth[7:].strip()
    return hmac.compare_digest(provided, expected_token)


def create_http_app(brain: OneBrain, auth_token: str | None) -> Starlette:
    dispatcher = MCPDispatcher(brain)

    async def dashboard_ui(request: Request) -> Response:
        return HTMLResponse(DASHBOARD_HTML)

    async def health(request: Request) -> Response:
        return JSONResponse({"status": "ok", "service": "onebrain"})

    async def mcp_endpoint(request: Request) -> Response:
        if not _verify_bearer(request, auth_token):
            return JSONResponse({"error": "unauthorized"}, status_code=401)
        try:
            payload = await request.json()
        except Exception as exc:
            return JSONResponse(
                {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": str(exc)}},
                status_code=400,
            )
        agent_header = request.headers.get("x-onebrain-agent", "").strip() or None
        resp = dispatcher.handle_request(payload, agent_id=agent_header)
        if resp is None:
            return Response(status_code=202)
        return JSONResponse(resp)

    async def inbox_endpoint(request: Request) -> Response:
        if not _verify_bearer(request, auth_token):
            return JSONResponse({"error": "unauthorized"}, status_code=401)

        content_type = request.headers.get("content-type", "").lower()
        headers = dict(request.headers)
        attachment_bytes: bytes | None = None
        attachment_mime = "application/octet-stream"

        if "multipart/form-data" in content_type:
            form = await request.form()
            content = str(form.get("content", ""))
            channel = str(form.get("channel", "mobile"))
            item_type = str(form.get("item_type", "media"))
            idem = form.get("idempotency_key")
            idempotency_key = str(idem) if idem is not None and str(idem) else None
            sensitivity = str(form.get("sensitivity", "normal"))
            origin = str(form.get("origin", "owner"))
            tags_raw = form.get("tags")
            tags = json.loads(str(tags_raw)) if tags_raw else []
            uploaded = form.get("file")
            if isinstance(uploaded, UploadFile):
                attachment_bytes = await uploaded.read()
                attachment_mime = uploaded.content_type or "application/octet-stream"
        else:
            body: dict[str, Any] = await request.json()
            content = str(body.get("content", ""))
            channel = str(body.get("channel", "mobile"))
            item_type = str(body.get("item_type", "text"))
            idempotency_key = body.get("idempotency_key")
            sensitivity = str(body.get("sensitivity", "normal"))
            origin = str(body.get("origin", "owner"))
            tags = list(body.get("tags") or [])

        res = brain.inbox_submit(
            content=content,
            channel=channel,
            item_type=item_type,
            idempotency_key=idempotency_key,
            tags=tags,
            sensitivity=sensitivity,
            origin=origin,
            attachment_bytes=attachment_bytes,
            attachment_mime=attachment_mime,
            headers=headers,
        )
        return JSONResponse(res)

    # --- Visual Dashboard Authenticated APIs --------------------------------

    async def api_overview(request: Request) -> Response:
        if not _verify_bearer(request, auth_token):
            return JSONResponse({"error": "unauthorized"}, status_code=401)
        return JSONResponse(brain.get_dashboard_overview())

    async def api_memories(request: Request) -> Response:
        if not _verify_bearer(request, auth_token):
            return JSONResponse({"error": "unauthorized"}, status_code=401)
        if request.method == "POST":
            body: dict[str, Any] = await request.json()
            res = brain.memory_add(
                str(body.get("content", "")),
                tags=list(body.get("tags") or []),
                sensitivity=str(body.get("sensitivity", "normal")),
                origin=str(body.get("origin", "owner")),
                importance=int(body.get("importance", 5)),
            )
            return JSONResponse(res)
        qp = request.query_params
        items = brain.list_memories(
            query=qp.get("q", ""),
            tag=qp.get("tag", ""),
            sensitivity=qp.get("sensitivity", ""),
            origin=qp.get("origin", ""),
            include_expired=qp.get("include_expired", "0") in {"1", "true", "yes"},
            limit=int(qp.get("limit", "100")),
        )
        return JSONResponse(items)

    async def api_memory_delete(request: Request) -> Response:
        if not _verify_bearer(request, auth_token):
            return JSONResponse({"error": "unauthorized"}, status_code=401)
        entry_id = str(request.path_params["entry_id"])
        return JSONResponse(brain.memory_forget(entry_id=entry_id))

    async def api_pending_resolve(request: Request) -> Response:
        if not _verify_bearer(request, auth_token):
            return JSONResponse({"error": "unauthorized"}, status_code=401)
        pending_id = str(request.path_params["pending_id"])
        decision = str(request.path_params["decision"])
        if decision not in {"approve", "reject"}:
            return JSONResponse({"error": "invalid decision"}, status_code=400)
        return JSONResponse(brain.resolve_pending(pending_id, approve=(decision == "approve")))

    async def api_session_toggle(request: Request) -> Response:
        if not _verify_bearer(request, auth_token):
            return JSONResponse({"error": "unauthorized"}, status_code=401)
        session_id = str(request.path_params["session_id"])
        body: dict[str, Any] = await request.json()
        return JSONResponse(
            brain.session_configure(session_id, paused=bool(body.get("paused", True)))
        )

    async def api_consolidate(request: Request) -> Response:
        if not _verify_bearer(request, auth_token):
            return JSONResponse({"error": "unauthorized"}, status_code=401)
        return JSONResponse(brain.consolidate())

    async def api_agents(request: Request) -> Response:
        if not _verify_bearer(request, auth_token):
            return JSONResponse({"error": "unauthorized"}, status_code=401)
        if request.method == "POST":
            body: dict[str, Any] = await request.json()
            res = brain.agent_policy_set(
                str(body["agent_id"]),
                enabled=body.get("enabled"),
                can_read=body.get("can_read"),
                can_write_memory=body.get("can_write_memory"),
                can_write_records=body.get("can_write_records"),
                can_manage_intents=body.get("can_manage_intents"),
                allowed_domains=body.get("allowed_domains"),
                blocked_domains=body.get("blocked_domains"),
                max_sensitivity=body.get("max_sensitivity"),
            )
            return JSONResponse(res)
        return JSONResponse(brain.agent_policy_list())

    async def api_agent_detail(request: Request) -> Response:
        if not _verify_bearer(request, auth_token):
            return JSONResponse({"error": "unauthorized"}, status_code=401)
        agent_id = str(request.path_params["agent_id"])
        if request.method == "DELETE":
            return JSONResponse(brain.agent_policy_delete(agent_id))
        body: dict[str, Any] = await request.json()
        res = brain.agent_policy_set(
            agent_id,
            enabled=body.get("enabled"),
            can_read=body.get("can_read"),
            can_write_memory=body.get("can_write_memory"),
            can_write_records=body.get("can_write_records"),
            can_manage_intents=body.get("can_manage_intents"),
            allowed_domains=body.get("allowed_domains"),
            blocked_domains=body.get("blocked_domains"),
            max_sensitivity=body.get("max_sensitivity"),
        )
        return JSONResponse(res)

    return Starlette(
        routes=[
            Route("/", dashboard_ui, methods=["GET"]),
            Route("/health", health, methods=["GET"]),
            Route("/mcp", mcp_endpoint, methods=["POST"]),
            Route("/inbox", inbox_endpoint, methods=["POST"]),
            Route("/api/overview", api_overview, methods=["GET"]),
            Route("/api/memories", api_memories, methods=["GET", "POST"]),
            Route("/api/memories/{entry_id}", api_memory_delete, methods=["DELETE"]),
            Route("/api/pending/{pending_id}/{decision}", api_pending_resolve, methods=["POST"]),
            Route("/api/sessions/{session_id}/toggle", api_session_toggle, methods=["POST"]),
            Route("/api/agents", api_agents, methods=["GET", "POST"]),
            Route("/api/agents/{agent_id}", api_agent_detail, methods=["PUT", "DELETE"]),
            Route("/api/consolidate", api_consolidate, methods=["POST"]),
        ]
    )


def run_http_server(
    brain: OneBrain,
    *,
    host: str = "127.0.0.1",
    port: int = 8765,
    auth_token: str | None = None,
) -> int:
    token = (auth_token or "").strip() or None
    if not is_loopback_host(host) and not token:
        raise SecurityPolicyError(
            f"Refusing to bind non-loopback host '{host}' without a non-empty auth token "
            "(set --token or ONEBRAIN_AUTH_TOKEN)."
        )
    app = create_http_app(brain, token)
    uvicorn.run(app, host=host, port=port, log_level="warning")
    return 0
