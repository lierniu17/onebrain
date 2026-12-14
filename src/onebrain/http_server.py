"""Streamable HTTP Remote MCP + Universal Inbox REST server."""

from __future__ import annotations

import hmac
import json
from typing import Any

import uvicorn
from starlette.applications import Starlette
from starlette.datastructures import UploadFile
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from onebrain.brain import OneBrain, SecurityPolicyError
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
        resp = dispatcher.handle_request(payload)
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

    return Starlette(
        routes=[
            Route("/health", health, methods=["GET"]),
            Route("/mcp", mcp_endpoint, methods=["POST"]),
            Route("/inbox", inbox_endpoint, methods=["POST"]),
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
