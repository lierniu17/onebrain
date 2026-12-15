"""Dual-protocol MCP JSON-RPC 2.0 dispatcher and local stdio server."""

from __future__ import annotations

import json
import sys
from typing import Any

from onebrain import __version__
from onebrain.brain import OneBrain

MCP_PROTOCOL_VERSION = "2025-03-26"

MCP_TOOLS: list[dict[str, Any]] = [
    {
        "name": "get_bootstrap_context",
        "description": "Return frozen personal brain snapshot (PROFILE, MEMORY, RULES) filtered by max_sensitivity and session state.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "session_id": {"type": "string"},
                "max_sensitivity": {
                    "type": "string",
                    "enum": ["normal", "private", "confidential"],
                },
                "active_project": {"type": "string"},
            },
        },
    },
    {
        "name": "memory_add",
        "description": "Add a durable or ephemeral memory entry with soft tags, sensitivity, provenance origin, and optional valid_until.",
        "inputSchema": {
            "type": "object",
            "required": ["content"],
            "properties": {
                "content": {"type": "string"},
                "tags": {"type": "array", "items": {"type": "string"}},
                "sensitivity": {"type": "string", "enum": ["normal", "private", "confidential"]},
                "origin": {"type": "string", "enum": ["owner", "agent", "untrusted", "cron"]},
                "valid_until": {"type": "number"},
                "importance": {"type": "integer", "minimum": 1, "maximum": 10},
                "source_ref": {"type": "string"},
                "project_key": {"type": "string"},
                "session_id": {"type": "string"},
            },
        },
    },
    {
        "name": "memory_search",
        "description": "Search memories via SQLite FTS5 (CJK + English) with sensitivity filtering, expiry exclusion, cron demotion, and project boost.",
        "inputSchema": {
            "type": "object",
            "required": ["query"],
            "properties": {
                "query": {"type": "string"},
                "tags": {"type": "array", "items": {"type": "string"}},
                "max_sensitivity": {
                    "type": "string",
                    "enum": ["normal", "private", "confidential"],
                },
                "active_project": {"type": "string"},
                "include_expired": {"type": "boolean"},
                "limit": {"type": "integer"},
                "session_id": {"type": "string"},
            },
        },
    },
    {
        "name": "memory_propose_edit",
        "description": "Propose an edit (add/patch/remove) to curated core Markdown. Unattended patch/remove are staged for human approval.",
        "inputSchema": {
            "type": "object",
            "required": ["target", "action"],
            "properties": {
                "target": {"type": "string", "enum": ["PROFILE.md", "MEMORY.md", "RULES.md"]},
                "action": {"type": "string", "enum": ["add", "patch", "remove"]},
                "content": {"type": "string"},
                "old_text": {"type": "string"},
                "reason": {"type": "string"},
                "origin": {"type": "string"},
                "unattended": {"type": "boolean"},
                "expected_hash": {"type": "string"},
            },
        },
    },
    {
        "name": "memory_forget",
        "description": "Cascading delete across SQLite, FTS5, Markdown files, inbox items, and unreferenced attachments.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "entry_id": {"type": "string"},
                "source_ref": {"type": "string"},
            },
        },
    },
    {
        "name": "intent_create",
        "description": "Create a standing intent (time or event reminder) with cooldown, max_fires, and expiry.",
        "inputSchema": {
            "type": "object",
            "required": ["title", "content"],
            "properties": {
                "title": {"type": "string"},
                "content": {"type": "string"},
                "trigger_type": {"type": "string", "enum": ["time", "event", "hybrid"]},
                "trigger_at": {"type": "number"},
                "keywords": {"type": "array", "items": {"type": "string"}},
                "tags": {"type": "array", "items": {"type": "string"}},
                "sensitivity": {"type": "string", "enum": ["normal", "private", "confidential"]},
                "cooldown_seconds": {"type": "integer"},
                "max_fires": {"type": "integer"},
                "expires_at": {"type": "number"},
            },
        },
    },
    {
        "name": "intent_match",
        "description": "Zero-LLM keyword/CJK and time matching against armed standing intents.",
        "inputSchema": {
            "type": "object",
            "required": ["message"],
            "properties": {
                "message": {"type": "string"},
                "max_sensitivity": {
                    "type": "string",
                    "enum": ["normal", "private", "confidential"],
                },
                "session_id": {"type": "string"},
            },
        },
    },
    {
        "name": "intent_update_status",
        "description": "Update a standing intent lifecycle status (pending/armed/fired/done/cancelled/expired).",
        "inputSchema": {
            "type": "object",
            "required": ["intent_id", "status"],
            "properties": {
                "intent_id": {"type": "string"},
                "status": {"type": "string"},
            },
        },
    },
    {
        "name": "record_add",
        "description": "Insert a structured record into universal records table (validated by Scenario Pack if registered, e.g., bill or meeting).",
        "inputSchema": {
            "type": "object",
            "required": ["domain", "title"],
            "properties": {
                "domain": {"type": "string"},
                "title": {"type": "string"},
                "payload": {"type": "object"},
                "metrics": {"type": "object"},
                "tags": {"type": "array", "items": {"type": "string"}},
                "sensitivity": {"type": "string", "enum": ["normal", "private", "confidential"]},
                "origin": {"type": "string"},
                "ts": {"type": "number"},
                "dedup_key": {"type": "string"},
                "session_id": {"type": "string"},
            },
        },
    },
    {
        "name": "record_query",
        "description": "Query and optionally run exact Scenario Pack SQL aggregations over records.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "domain": {"type": "string"},
                "tags": {"type": "array", "items": {"type": "string"}},
                "max_sensitivity": {
                    "type": "string",
                    "enum": ["normal", "private", "confidential"],
                },
                "after_ts": {"type": "number"},
                "before_ts": {"type": "number"},
                "aggregate": {"type": "boolean"},
                "session_id": {"type": "string"},
            },
        },
    },
    {
        "name": "action_propose",
        "description": "Stage a high-risk external action (e.g., send_email, delete_data) into the human approval queue.",
        "inputSchema": {
            "type": "object",
            "required": ["action_type", "payload"],
            "properties": {
                "action_type": {"type": "string"},
                "payload": {"type": "object"},
                "reason": {"type": "string"},
                "origin": {"type": "string"},
            },
        },
    },
    {
        "name": "session_configure",
        "description": "Configure per-session OneBrain switch (mode: off/cli/full, max_sensitivity, paused, active_project).",
        "inputSchema": {
            "type": "object",
            "required": ["session_id"],
            "properties": {
                "session_id": {"type": "string"},
                "mode": {"type": "string", "enum": ["off", "cli", "full"]},
                "max_sensitivity": {
                    "type": "string",
                    "enum": ["normal", "private", "confidential"],
                },
                "paused": {"type": "boolean"},
                "active_project": {"type": "string"},
            },
        },
    },
    {
        "name": "plugin_list",
        "description": "Discover installed OneBrain scenario plugins on demand (progressive disclosure). Pass query or domain to inspect field schemas, aggregations, and skill snippets without bloating context.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "domain": {"type": "string"},
                "include_disabled": {"type": "boolean"},
            },
        },
    },
    {
        "name": "plugin_action",
        "description": "Invoke a custom action exposed by an enabled, trusted Python plugin without registering extra top-level MCP tools.",
        "inputSchema": {
            "type": "object",
            "required": ["domain", "action"],
            "properties": {
                "domain": {"type": "string"},
                "action": {"type": "string"},
                "args": {"type": "object"},
                "session_id": {"type": "string"},
            },
        },
    },
]


class MCPDispatcher:
    """Protocol-agnostic MCP JSON-RPC 2.0 request handler with per-agent permission enforcement."""

    def __init__(self, brain: OneBrain, *, default_agent_id: str | None = None) -> None:
        self.brain = brain
        self.default_agent_id = default_agent_id.strip().lower() if default_agent_id else None

    def _dispatch_tool(
        self, name: str, args: dict[str, Any], *, agent_id: str | None = None
    ) -> Any:
        eff_agent = agent_id or self.default_agent_id
        if name == "get_bootstrap_context":
            return self.brain.get_bootstrap_context(**args, agent_id=eff_agent)
        if name == "memory_add":
            return self.brain.memory_add(**args, agent_id=eff_agent)
        if name == "memory_search":
            return self.brain.memory_search(**args, agent_id=eff_agent)
        if name == "memory_propose_edit":
            return self.brain.memory_propose_edit(**args, agent_id=eff_agent)
        if name == "memory_forget":
            self.brain._enforce_agent_permission(eff_agent, "write_memory")
            return self.brain.memory_forget(**args)
        if name == "intent_create":
            return self.brain.intent_create(**args, agent_id=eff_agent)
        if name == "intent_match":
            return self.brain.intent_match(**args, agent_id=eff_agent)
        if name == "intent_update_status":
            self.brain._enforce_agent_permission(eff_agent, "manage_intents")
            return self.brain.intent_update_status(**args)
        if name == "record_add":
            return self.brain.record_add(**args, agent_id=eff_agent)
        if name == "record_query":
            return self.brain.record_query(**args, agent_id=eff_agent)
        if name == "action_propose":
            return self.brain.action_propose(**args)
        if name == "session_configure":
            return self.brain.session_configure(**args)
        if name == "plugin_list":
            return self.brain.list_plugins(**args, agent_id=eff_agent)
        if name == "plugin_action":
            return self.brain.plugin_run_action(**args, agent_id=eff_agent)
        raise KeyError(f"Unknown MCP tool: {name}")

    def handle_request(
        self, req: dict[str, Any], *, agent_id: str | None = None
    ) -> dict[str, Any] | None:
        req_id = req.get("id")
        method = str(req.get("method", ""))
        params = req.get("params") or {}

        # Notifications have no id and expect no reply
        if req_id is None and method.startswith("notifications/"):
            return None

        try:
            if method == "initialize":
                client_info = params.get("clientInfo") or {}
                client_name = str(client_info.get("name", "")).strip().lower()
                if not self.default_agent_id and client_name:
                    self.default_agent_id = client_name
                eff = agent_id or self.default_agent_id
                if eff:
                    self.brain.ensure_agent_registered(eff)
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "protocolVersion": MCP_PROTOCOL_VERSION,
                        "capabilities": {"tools": {}},
                        "serverInfo": {"name": "onebrain", "version": __version__},
                    },
                }
            if method == "ping":
                return {"jsonrpc": "2.0", "id": req_id, "result": {}}
            if method == "tools/list":
                return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": MCP_TOOLS}}
            if method == "resources/list":
                return {"jsonrpc": "2.0", "id": req_id, "result": {"resources": []}}
            if method == "prompts/list":
                return {"jsonrpc": "2.0", "id": req_id, "result": {"prompts": []}}
            if method == "tools/call":
                tool_name = str(params.get("name", ""))
                tool_args = dict(params.get("arguments") or {})
                output = self._dispatch_tool(tool_name, tool_args, agent_id=agent_id)
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "content": [
                            {
                                "type": "text",
                                "text": json.dumps(output, ensure_ascii=False),
                            }
                        ],
                        "structuredContent": output
                        if isinstance(output, dict)
                        else {"items": output},
                        "isError": False,
                    },
                }
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32601, "message": f"Method not found: {method}"},
            }
        except Exception as exc:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32000, "message": str(exc)},
            }


def run_stdio_server(brain: OneBrain, *, agent_id: str | None = None) -> int:
    dispatcher = MCPDispatcher(brain, default_agent_id=agent_id)
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError as exc:
            resp: dict[str, Any] | None = {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32700, "message": f"Parse error: {exc}"},
            }
        else:
            resp = dispatcher.handle_request(req)
        if resp is not None:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()
    return 0
