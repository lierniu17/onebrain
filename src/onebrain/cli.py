"""OneBrain CLI entrypoint (`onebrain` / alias `upb`)."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

from onebrain.adapters import OpenAICompatibleAdapter
from onebrain.brain import OneBrain, OneBrainError
from onebrain.connectors import SUPPORTED_CLIENTS, connect_client
from onebrain.http_server import run_http_server
from onebrain.mcp_server import run_stdio_server
from onebrain.plugins import PluginError


def _resolve_home(cli_home: str | None) -> Path:
    if cli_home:
        return Path(cli_home).expanduser().resolve()
    env_home = os.environ.get("ONEBRAIN_HOME", "").strip()
    if env_home:
        return Path(env_home).expanduser().resolve()
    return (Path.cwd() / ".onebrain").resolve()


def _print_json(data: Any) -> None:
    sys.stdout.write(json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="onebrain",
        description="OneBrain — Self-hosted universal personal memory & multi-scenario brain hub.",
    )
    parser.add_argument(
        "--home",
        default=None,
        help="Path to OneBrain data directory (default: $ONEBRAIN_HOME or ./.onebrain)",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    # init
    p_init = sub.add_parser(
        "init", help="Idempotently initialize OneBrain workspace (Markdown + SQLite WAL)."
    )
    p_init.add_argument("--home", default=None, dest="sub_home")

    # mcp (stdio)
    p_mcp = sub.add_parser("mcp", help="Run local stdio MCP JSON-RPC 2.0 server.")
    p_mcp.add_argument("--home", default=None, dest="sub_home")
    p_mcp.add_argument(
        "--agent",
        default=None,
        help="Explicit Agent ID for per-agent policy enforcement (or set ONEBRAIN_AGENT_ID)",
    )

    # serve (Streamable HTTP MCP + /inbox)
    p_serve = sub.add_parser(
        "serve", help="Run Streamable HTTP Remote MCP + Universal Inbox REST server."
    )
    p_serve.add_argument("--home", default=None, dest="sub_home")
    p_serve.add_argument("--host", default="127.0.0.1")
    p_serve.add_argument("--port", type=int, default=8765)
    p_serve.add_argument(
        "--token", default=None, help="Bearer auth token (or set ONEBRAIN_AUTH_TOKEN)"
    )

    # bootstrap
    p_boot = sub.add_parser("bootstrap", help="Print frozen bootstrap snapshot for hook injection.")
    p_boot.add_argument("--home", default=None, dest="sub_home")
    p_boot.add_argument("--session-id", default=None)
    p_boot.add_argument("--max-sensitivity", default="normal")
    p_boot.add_argument("--active-project", default=None)

    # consolidate
    p_cons = sub.add_parser("consolidate", help="Run nightly memory consolidation sweep.")
    p_cons.add_argument("--home", default=None, dest="sub_home")

    # connect
    p_conn = sub.add_parser(
        "connect", help="Generate idempotent connector config & hooks for an AI client."
    )
    p_conn.add_argument("client", choices=list(SUPPORTED_CLIENTS))
    p_conn.add_argument("--home", default=None, dest="sub_home")
    p_conn.add_argument("--target-dir", default=".")
    p_conn.add_argument("--remote-url", default=None)

    # session / pause / resume
    p_sess = sub.add_parser(
        "session", help="Configure per-session mode (off/cli/full) and sensitivity cap."
    )
    p_sess.add_argument("session_id")
    p_sess.add_argument("--home", default=None, dest="sub_home")
    p_sess.add_argument("--mode", choices=["off", "cli", "full"], default=None)
    p_sess.add_argument(
        "--max-sensitivity", choices=["normal", "private", "confidential"], default=None
    )
    p_sess.add_argument("--active-project", default=None)

    p_pause = sub.add_parser(
        "pause", help="Silence OneBrain recording & intent firing for a session."
    )
    p_pause.add_argument("session_id")
    p_pause.add_argument("--home", default=None, dest="sub_home")

    p_resume = sub.add_parser("resume", help="Resume OneBrain for a paused session.")
    p_resume.add_argument("session_id")
    p_resume.add_argument("--home", default=None, dest="sub_home")

    # pending
    p_pend = sub.add_parser(
        "pending", help="List, approve, or reject staged memory edits and actions."
    )
    pend_sub = p_pend.add_subparsers(dest="pending_action", required=True)
    pl = pend_sub.add_parser("list")
    pl.add_argument("--home", default=None, dest="sub_home")
    pl.add_argument("--status", default="pending")
    pa = pend_sub.add_parser("approve")
    pa.add_argument("pending_id")
    pa.add_argument("--home", default=None, dest="sub_home")
    pr = pend_sub.add_parser("reject")
    pr.add_argument("pending_id")
    pr.add_argument("--home", default=None, dest="sub_home")

    # forget
    p_forget = sub.add_parser("forget", help="Cascading purge of a memory entry or source_ref.")
    p_forget.add_argument("--home", default=None, dest="sub_home")
    p_forget.add_argument("--entry-id", default=None)
    p_forget.add_argument("--source-ref", default=None)

    # pack (legacy alias)
    p_pack = sub.add_parser("pack", help="Inspect registered Scenario Packs / Plugins.")
    pack_sub = p_pack.add_subparsers(dest="pack_action", required=True)
    pkl = pack_sub.add_parser("list")
    pkl.add_argument("--home", default=None, dest="sub_home")

    # plugin
    p_plug = sub.add_parser(
        "plugin", help="Manage built-in and user plugins (YAML & trusted Python)."
    )
    plug_sub = p_plug.add_subparsers(dest="plugin_action", required=True)
    pgl = plug_sub.add_parser("list")
    pgl.add_argument("--home", default=None, dest="sub_home")
    pgl.add_argument("--query", default="")
    pgl.add_argument("--all", action="store_true", dest="include_disabled")

    for act in ("enable", "disable", "pin", "unpin", "trust", "remove"):
        pa_cmd = plug_sub.add_parser(act)
        pa_cmd.add_argument("domain")
        pa_cmd.add_argument("--home", default=None, dest="sub_home")

    pgc = plug_sub.add_parser(
        "create", help="Install a zero-code plugin.yaml from file or inline YAML."
    )
    pgc.add_argument("--file", default=None, help="Path to plugin.yaml file")
    pgc.add_argument("--yaml", default=None, help="Inline YAML string")
    pgc.add_argument("--home", default=None, dest="sub_home")

    # backup
    p_bak = sub.add_parser("backup", help="Create a consistent SQLite VACUUM INTO hot backup.")
    p_bak.add_argument("--home", default=None, dest="sub_home")
    p_bak.add_argument("--out", required=True, help="Output backup directory")

    # Quick CLI-mode commands: memory add / search / record add / bill add
    p_mem = sub.add_parser("memory", help="Quick CLI memory operations.")
    mem_sub = p_mem.add_subparsers(dest="mem_action", required=True)
    ma = mem_sub.add_parser("add")
    ma.add_argument("content")
    ma.add_argument("--home", default=None, dest="sub_home")
    ma.add_argument("--tags", nargs="*", default=[])
    ma.add_argument("--sensitivity", default="normal")
    ma.add_argument("--importance", type=int, default=5)

    p_search = sub.add_parser("search", help="Quick CLI FTS5 search.")
    p_search.add_argument("query")
    p_search.add_argument("--home", default=None, dest="sub_home")
    p_search.add_argument("--max-sensitivity", default="confidential")

    p_rec = sub.add_parser("record", help="Quick CLI structured record operations.")
    rec_sub = p_rec.add_subparsers(dest="rec_action", required=True)
    ra = rec_sub.add_parser("add")
    ra.add_argument("--domain", required=True)
    ra.add_argument("--title", required=True)
    ra.add_argument("--payload", default="{}")
    ra.add_argument("--tags", nargs="*", default=[])
    ra.add_argument("--home", default=None, dest="sub_home")

    p_bill = sub.add_parser("bill", help="Quick CLI bill recording (integer cents).")
    bill_sub = p_bill.add_subparsers(dest="bill_action", required=True)
    ba = bill_sub.add_parser("add")
    ba.add_argument("--amount-cents", type=int, required=True)
    ba.add_argument("--title", required=True)
    ba.add_argument("--category", default="未分类")
    ba.add_argument("--tx-type", default="expense")
    ba.add_argument("--channel", default="manual")
    ba.add_argument("--dedup-key", default=None)
    ba.add_argument("--home", default=None, dest="sub_home")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    home = _resolve_home(getattr(args, "sub_home", None) or args.home)

    adapter = OpenAICompatibleAdapter.from_env()
    brain = OneBrain(home, model_adapter=adapter)
    try:
        cmd = args.command
        if cmd == "init":
            _print_json(brain.init_workspace())
            return 0
        if cmd == "mcp":
            brain.init_workspace()
            agent_id = args.agent or os.environ.get("ONEBRAIN_AGENT_ID")
            return run_stdio_server(brain, agent_id=agent_id)
        if cmd == "serve":
            brain.init_workspace()
            token = args.token or os.environ.get("ONEBRAIN_AUTH_TOKEN")
            return run_http_server(brain, host=args.host, port=args.port, auth_token=token)
        if cmd == "bootstrap":
            res = brain.get_bootstrap_context(
                session_id=args.session_id,
                max_sensitivity=args.max_sensitivity,
                active_project=args.active_project,
            )
            sys.stdout.write(str(res["prompt"]) + "\n")
            return 0
        if cmd == "consolidate":
            _print_json(brain.consolidate())
            return 0
        if cmd == "connect":
            _print_json(
                connect_client(
                    args.client,
                    home=home,
                    target_dir=Path(args.target_dir).expanduser().resolve(),
                    remote_url=args.remote_url,
                )
            )
            return 0
        if cmd == "session":
            _print_json(
                brain.session_configure(
                    args.session_id,
                    mode=args.mode,
                    max_sensitivity=args.max_sensitivity,
                    active_project=args.active_project,
                )
            )
            return 0
        if cmd == "pause":
            _print_json(brain.session_configure(args.session_id, paused=True))
            return 0
        if cmd == "resume":
            _print_json(brain.session_configure(args.session_id, paused=False))
            return 0
        if cmd == "pending":
            if args.pending_action == "list":
                _print_json(brain.list_pending(status=args.status))
            elif args.pending_action == "approve":
                _print_json(brain.resolve_pending(args.pending_id, approve=True))
            elif args.pending_action == "reject":
                _print_json(brain.resolve_pending(args.pending_id, approve=False))
            return 0
        if cmd == "forget":
            _print_json(brain.memory_forget(entry_id=args.entry_id, source_ref=args.source_ref))
            return 0
        if cmd == "pack":
            _print_json(brain.list_packs())
            return 0
        if cmd == "plugin":
            act = args.plugin_action
            if act == "list":
                _print_json(
                    brain.list_plugins(
                        query=args.query,
                        include_disabled=bool(args.include_disabled),
                        include_schema=True,
                    )
                )
            elif act == "enable":
                _print_json(brain.plugin_set_state(args.domain, enabled=True))
            elif act == "disable":
                _print_json(brain.plugin_set_state(args.domain, enabled=False))
            elif act == "pin":
                _print_json(brain.plugin_set_state(args.domain, pinned=True))
            elif act == "unpin":
                _print_json(brain.plugin_set_state(args.domain, pinned=False))
            elif act == "trust":
                _print_json(brain.plugin_set_state(args.domain, trusted=True))
            elif act == "remove":
                _print_json(brain.plugin_delete(args.domain))
            elif act == "create":
                if args.file:
                    yaml_text = Path(args.file).expanduser().read_text(encoding="utf-8")
                elif args.yaml:
                    yaml_text = args.yaml
                else:
                    raise ValueError("Provide --file <path/to/plugin.yaml> or --yaml '<content>'")
                _print_json(brain.plugin_create(yaml_text))
            return 0
        if cmd == "backup":
            _print_json(brain.backup(args.out))
            return 0
        if cmd == "memory" and args.mem_action == "add":
            _print_json(
                brain.memory_add(
                    args.content,
                    tags=args.tags,
                    sensitivity=args.sensitivity,
                    importance=args.importance,
                )
            )
            return 0
        if cmd == "search":
            _print_json(brain.memory_search(args.query, max_sensitivity=args.max_sensitivity))
            return 0
        if cmd == "record" and args.rec_action == "add":
            _print_json(
                brain.record_add(
                    domain=args.domain,
                    title=args.title,
                    payload=json.loads(args.payload),
                    tags=args.tags,
                )
            )
            return 0
        if cmd == "bill" and args.bill_action == "add":
            _print_json(
                brain.record_add(
                    domain="bill",
                    title=args.title,
                    tags=["life", "bill"],
                    dedup_key=args.dedup_key,
                    payload={
                        "amount_cents": args.amount_cents,
                        "currency": "CNY",
                        "tx_type": args.tx_type,
                        "category": args.category,
                        "channel": args.channel,
                    },
                )
            )
            return 0
        parser.error(f"Unknown command: {cmd}")
        return 2
    except (OneBrainError, PluginError, ValueError, KeyError) as exc:
        sys.stderr.write(f"onebrain error: {exc}\n")
        return 1
    finally:
        brain.close()


if __name__ == "__main__":
    sys.exit(main())
