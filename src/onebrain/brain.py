"""Core OneBrain engine: unified Markdown + SQLite WAL store, FTS5, provenance, intents, packs, and dual-mode digestion."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
import os
import re
import shutil
import sqlite3
import tempfile
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from onebrain.adapters import ModelAdapter
from onebrain.plugins import (
    PluginError,
    PluginSpec,
    PluginTrustError,
    discover_plugins,
    match_plugin_query,
    parse_plugin_yaml,
    validate_domain_name,
)
from onebrain.security import (
    PROMOTION_BLOCKED_ORIGINS,
    SENSITIVITY_ORDER,
    filter_markdown_by_sensitivity,
    is_loop_guarded,
    normalize_origin,
    normalize_sensitivity,
    scrub_secrets,
    sensitivity_allowed,
)

DEFAULT_PROFILE_MD = """# Profile

- Role: OneBrain Operator
- Communication: Direct, concise, structured.
"""

DEFAULT_MEMORY_MD = """# Memory

- OneBrain initialized as single source of truth.
"""

DEFAULT_RULES_MD = """# Rules

- Preserve human-authored notes; never delete curated memory unattended.
- Use integer cents for financial records.
- Stage external/destructive actions for explicit human approval.
"""

DEFAULT_DREAMS_MD = """# Dreams (Consolidation Audit Log)

"""

_CJK_CHAR_RE = re.compile(r"[\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]")
_ALLOWED_CORE_FILES = frozenset({"PROFILE.md", "MEMORY.md", "RULES.md"})

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS memory_entries (
    id TEXT PRIMARY KEY,
    content TEXT NOT NULL,
    tags_json TEXT NOT NULL,
    sensitivity TEXT NOT NULL CHECK(sensitivity IN ('normal','private','confidential')),
    origin TEXT NOT NULL CHECK(origin IN ('owner','agent','untrusted','cron')),
    source_ref TEXT,
    project_key TEXT,
    importance INTEGER NOT NULL DEFAULT 5,
    valid_until REAL,
    recall_count INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    archived_at REAL
);

CREATE VIRTUAL TABLE IF NOT EXISTS fts_index USING fts5(
    entry_id UNINDEXED,
    content,
    tags_text,
    tokenize='trigram'
);

CREATE TABLE IF NOT EXISTS standing_intents (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    content TEXT NOT NULL,
    trigger_type TEXT NOT NULL CHECK(trigger_type IN ('time','event','hybrid')),
    trigger_at REAL,
    keywords_json TEXT NOT NULL,
    tags_json TEXT NOT NULL,
    sensitivity TEXT NOT NULL CHECK(sensitivity IN ('normal','private','confidential')),
    status TEXT NOT NULL CHECK(status IN ('pending','armed','fired','done','cancelled','expired')),
    cooldown_seconds INTEGER NOT NULL DEFAULT 86400,
    max_fires INTEGER NOT NULL DEFAULT 3,
    fire_count INTEGER NOT NULL DEFAULT 0,
    last_fired_at REAL,
    expires_at REAL,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS records (
    id TEXT PRIMARY KEY,
    domain TEXT NOT NULL,
    ts REAL NOT NULL,
    title TEXT NOT NULL,
    tags_json TEXT NOT NULL,
    sensitivity TEXT NOT NULL CHECK(sensitivity IN ('normal','private','confidential')),
    origin TEXT NOT NULL CHECK(origin IN ('owner','agent','untrusted','cron')),
    dedup_key TEXT,
    metrics_json TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_records_domain_ts ON records(domain, ts);
CREATE UNIQUE INDEX IF NOT EXISTS idx_records_domain_dedup
    ON records(domain, dedup_key) WHERE dedup_key IS NOT NULL;

CREATE TABLE IF NOT EXISTS inbox_items (
    id TEXT PRIMARY KEY,
    idempotency_key TEXT UNIQUE,
    channel TEXT NOT NULL,
    item_type TEXT NOT NULL,
    raw_content TEXT NOT NULL,
    scrubbed_content TEXT NOT NULL,
    tags_json TEXT NOT NULL,
    sensitivity TEXT NOT NULL CHECK(sensitivity IN ('normal','private','confidential')),
    origin TEXT NOT NULL CHECK(origin IN ('owner','agent','untrusted','cron')),
    attachment_sha256 TEXT,
    status TEXT NOT NULL CHECK(status IN ('pending','digested','deferred','failed')),
    digest_result_json TEXT,
    created_at REAL NOT NULL,
    processed_at REAL
);

CREATE TABLE IF NOT EXISTS pending_edits (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL CHECK(kind IN ('memory_edit','action')),
    target TEXT NOT NULL,
    action TEXT NOT NULL,
    old_text TEXT,
    new_content TEXT,
    reason TEXT,
    origin TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('pending','approved','rejected')),
    created_at REAL NOT NULL,
    resolved_at REAL
);

CREATE TABLE IF NOT EXISTS preimages (
    id TEXT PRIMARY KEY,
    target_file TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    content TEXT NOT NULL,
    reason TEXT,
    created_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS session_states (
    session_id TEXT PRIMARY KEY,
    mode TEXT NOT NULL CHECK(mode IN ('off','cli','full')),
    max_sensitivity TEXT NOT NULL CHECK(max_sensitivity IN ('normal','private','confidential')),
    paused INTEGER NOT NULL DEFAULT 0,
    active_project TEXT,
    updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_logs (
    id TEXT PRIMARY KEY,
    ts REAL NOT NULL,
    actor TEXT NOT NULL,
    action TEXT NOT NULL,
    target TEXT,
    details_json TEXT NOT NULL,
    tokens_in INTEGER NOT NULL DEFAULT 0,
    tokens_out INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS attachments_meta (
    sha256 TEXT PRIMARY KEY,
    rel_path TEXT NOT NULL,
    mime_type TEXT NOT NULL,
    size_bytes INTEGER NOT NULL,
    created_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS agent_policies (
    agent_id TEXT PRIMARY KEY,
    enabled INTEGER NOT NULL DEFAULT 1,
    can_read INTEGER NOT NULL DEFAULT 1,
    can_write_memory INTEGER NOT NULL DEFAULT 1,
    can_write_records INTEGER NOT NULL DEFAULT 1,
    can_manage_intents INTEGER NOT NULL DEFAULT 1,
    allowed_domains_json TEXT NOT NULL DEFAULT '[]',
    blocked_domains_json TEXT NOT NULL DEFAULT '[]',
    max_sensitivity TEXT NOT NULL DEFAULT 'confidential' CHECK(max_sensitivity IN ('normal','private','confidential')),
    updated_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS plugin_states (
    domain TEXT PRIMARY KEY,
    enabled INTEGER NOT NULL DEFAULT 1,
    trusted INTEGER NOT NULL DEFAULT 0,
    pinned INTEGER NOT NULL DEFAULT 0,
    updated_at REAL NOT NULL
);
"""


class OneBrainError(Exception):
    """Base error for OneBrain."""


class BudgetExceededError(OneBrainError):
    """Raised when a curated core Markdown file exceeds its character budget."""


class ConcurrencyConflictError(OneBrainError):
    """Raised when optimistic lock hash check fails on a Markdown write."""


class SecurityPolicyError(OneBrainError):
    """Raised when an operation violates provenance, sensitivity, or network bind policy."""


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, path)
    except Exception:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise


def _keyword_matches(message: str, keyword: str) -> bool:
    kw = keyword.strip()
    if not kw:
        return False
    if _CJK_CHAR_RE.search(kw):
        return kw in message
    if len(kw) <= 1:
        return False
    pattern = re.compile(rf"\b{re.escape(kw)}\b", re.IGNORECASE)
    return pattern.search(message) is not None


class OneBrain:
    """Unified personal memory & multi-scenario brain engine."""

    def __init__(
        self,
        home: str | Path,
        *,
        model_adapter: ModelAdapter | None = None,
        profile_char_limit: int = 2500,
        memory_char_limit: int = 2200,
        rules_char_limit: int = 2500,
        max_calls_per_hour: int = 60,
        max_calls_per_day: int = 300,
        max_tokens_per_day: int = 500_000,
        plugin_context_max_items: int = 12,
        plugin_context_char_limit: int = 600,
    ) -> None:
        self.home = Path(home)
        self.db_path = self.home / "brain.sqlite"
        self.model_adapter = model_adapter
        self.profile_char_limit = profile_char_limit
        self.memory_char_limit = memory_char_limit
        self.rules_char_limit = rules_char_limit
        self.max_calls_per_hour = max_calls_per_hour
        self.max_calls_per_day = max_calls_per_day
        self.max_tokens_per_day = max_tokens_per_day
        self.plugin_context_max_items = plugin_context_max_items
        self.plugin_context_char_limit = plugin_context_char_limit
        self._lock = threading.RLock()
        self._conn: sqlite3.Connection | None = None
        self._frozen_snapshots: dict[tuple[str, str, str, str], dict[str, Any]] = {}

    def _get_conn(self) -> sqlite3.Connection:
        with self._lock:
            if self._conn is None:
                self.home.mkdir(parents=True, exist_ok=True)
                conn = sqlite3.connect(
                    str(self.db_path),
                    timeout=10.0,
                    check_same_thread=False,
                )
                conn.row_factory = sqlite3.Row
                conn.execute("PRAGMA journal_mode=WAL;")
                conn.execute("PRAGMA busy_timeout=5000;")
                conn.execute("PRAGMA foreign_keys=ON;")
                conn.executescript(_SCHEMA_SQL)
                conn.commit()
                self._conn = conn
            return self._conn

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None

    def init_workspace(self) -> dict[str, Any]:
        with self._lock:
            self.home.mkdir(parents=True, exist_ok=True)
            (self.home / "daily").mkdir(parents=True, exist_ok=True)
            (self.home / "attachments").mkdir(parents=True, exist_ok=True)
            (self.home / "plugins").mkdir(parents=True, exist_ok=True)

            defaults = {
                "PROFILE.md": DEFAULT_PROFILE_MD,
                "MEMORY.md": DEFAULT_MEMORY_MD,
                "RULES.md": DEFAULT_RULES_MD,
                "DREAMS.md": DEFAULT_DREAMS_MD,
            }
            created: list[str] = []
            for fname, content in defaults.items():
                fpath = self.home / fname
                if not fpath.exists():
                    _atomic_write_text(fpath, content)
                    created.append(fname)

            self._get_conn()
            self._audit(
                "system", "init_workspace", str(self.home), {"created": created}, status="ok"
            )
            return {"home": str(self.home), "created": created, "db_path": str(self.db_path)}

    def _audit(
        self,
        actor: str,
        action: str,
        target: str | None,
        details: dict[str, Any],
        *,
        tokens_in: int = 0,
        tokens_out: int = 0,
        status: str = "ok",
    ) -> None:
        conn = self._get_conn()
        safe_details = scrub_secrets(json.dumps(details, ensure_ascii=False))
        conn.execute(
            """
            INSERT INTO audit_logs (id, ts, actor, action, target, details_json, tokens_in, tokens_out, status)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                f"aud_{uuid.uuid4().hex[:12]}",
                time.time(),
                actor,
                action,
                target,
                safe_details,
                tokens_in,
                tokens_out,
                status,
            ),
        )
        conn.commit()

    def _get_session_state(self, session_id: str | None) -> dict[str, Any] | None:
        if not session_id:
            return None
        conn = self._get_conn()
        row = conn.execute(
            "SELECT * FROM session_states WHERE session_id = ?", (session_id,)
        ).fetchone()
        if row is None:
            return None
        return {
            "session_id": row["session_id"],
            "mode": row["mode"],
            "max_sensitivity": row["max_sensitivity"],
            "paused": bool(row["paused"]),
            "active_project": row["active_project"],
        }

    def _is_session_muted(self, session_id: str | None) -> bool:
        state = self._get_session_state(session_id)
        if state is None:
            return False
        return state["mode"] == "off" or bool(state["paused"])

    def _effective_sensitivity(
        self, caller_max: str, session_id: str | None, agent_id: str | None = None
    ) -> str:
        eff = normalize_sensitivity(caller_max)
        state = self._get_session_state(session_id)
        if state is not None:
            sess_max = normalize_sensitivity(state["max_sensitivity"])
            if SENSITIVITY_ORDER[sess_max] < SENSITIVITY_ORDER[eff]:
                eff = sess_max
        if agent_id:
            pol = self._get_agent_policy(agent_id)
            if pol is not None:
                ag_max = normalize_sensitivity(str(pol["max_sensitivity"]))
                if SENSITIVITY_ORDER[ag_max] < SENSITIVITY_ORDER[eff]:
                    eff = ag_max
        return eff

    def _get_agent_policy(self, agent_id: str | None) -> dict[str, Any] | None:
        if not agent_id or not agent_id.strip():
            return None
        aid = agent_id.strip().lower()
        conn = self._get_conn()
        row = conn.execute("SELECT * FROM agent_policies WHERE agent_id = ?", (aid,)).fetchone()
        if row is None:
            return None
        return {
            "agent_id": str(row["agent_id"]),
            "enabled": bool(row["enabled"]),
            "can_read": bool(row["can_read"]),
            "can_write_memory": bool(row["can_write_memory"]),
            "can_write_records": bool(row["can_write_records"]),
            "can_manage_intents": bool(row["can_manage_intents"]),
            "allowed_domains": json.loads(row["allowed_domains_json"]),
            "blocked_domains": json.loads(row["blocked_domains_json"]),
            "max_sensitivity": str(row["max_sensitivity"]),
            "updated_at": float(row["updated_at"]),
        }

    def ensure_agent_registered(self, agent_id: str) -> dict[str, Any]:
        """Auto-register an unknown calling agent with default full permissions so it appears in Dashboard."""
        aid = agent_id.strip().lower()
        if not aid:
            raise ValueError("agent_id cannot be empty")
        with self._lock:
            existing = self._get_agent_policy(aid)
            if existing is not None:
                return existing
            return self.agent_policy_set(aid)

    def agent_policy_set(
        self,
        agent_id: str,
        *,
        enabled: bool | None = None,
        can_read: bool | None = None,
        can_write_memory: bool | None = None,
        can_write_records: bool | None = None,
        can_manage_intents: bool | None = None,
        allowed_domains: list[str] | None = None,
        blocked_domains: list[str] | None = None,
        max_sensitivity: str | None = None,
    ) -> dict[str, Any]:
        aid = agent_id.strip().lower()
        if not aid:
            raise ValueError("agent_id cannot be empty")
        with self._lock:
            conn = self._get_conn()
            cur = self._get_agent_policy(aid) or {
                "agent_id": aid,
                "enabled": True,
                "can_read": True,
                "can_write_memory": True,
                "can_write_records": True,
                "can_manage_intents": True,
                "allowed_domains": [],
                "blocked_domains": [],
                "max_sensitivity": "confidential",
            }
            new_enabled = cur["enabled"] if enabled is None else bool(enabled)
            new_read = cur["can_read"] if can_read is None else bool(can_read)
            new_wmem = (
                cur["can_write_memory"] if can_write_memory is None else bool(can_write_memory)
            )
            new_wrec = (
                cur["can_write_records"] if can_write_records is None else bool(can_write_records)
            )
            new_int = (
                cur["can_manage_intents"]
                if can_manage_intents is None
                else bool(can_manage_intents)
            )
            new_allow = (
                cur["allowed_domains"]
                if allowed_domains is None
                else sorted({d.strip().lower() for d in allowed_domains if d.strip()})
            )
            new_block = (
                cur["blocked_domains"]
                if blocked_domains is None
                else sorted({d.strip().lower() for d in blocked_domains if d.strip()})
            )
            new_sens = (
                cur["max_sensitivity"]
                if max_sensitivity is None
                else normalize_sensitivity(max_sensitivity)
            )
            now = time.time()
            conn.execute(
                """
                INSERT INTO agent_policies (
                    agent_id, enabled, can_read, can_write_memory, can_write_records,
                    can_manage_intents, allowed_domains_json, blocked_domains_json,
                    max_sensitivity, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(agent_id) DO UPDATE SET
                    enabled = excluded.enabled,
                    can_read = excluded.can_read,
                    can_write_memory = excluded.can_write_memory,
                    can_write_records = excluded.can_write_records,
                    can_manage_intents = excluded.can_manage_intents,
                    allowed_domains_json = excluded.allowed_domains_json,
                    blocked_domains_json = excluded.blocked_domains_json,
                    max_sensitivity = excluded.max_sensitivity,
                    updated_at = excluded.updated_at
                """,
                (
                    aid,
                    int(new_enabled),
                    int(new_read),
                    int(new_wmem),
                    int(new_wrec),
                    int(new_int),
                    json.dumps(new_allow, ensure_ascii=False),
                    json.dumps(new_block, ensure_ascii=False),
                    new_sens,
                    now,
                ),
            )
            conn.commit()
            self._frozen_snapshots.clear()
            self._audit(
                "owner",
                "agent_policy_set",
                aid,
                {
                    "enabled": new_enabled,
                    "can_read": new_read,
                    "can_write_memory": new_wmem,
                    "can_write_records": new_wrec,
                    "can_manage_intents": new_int,
                    "blocked_domains": new_block,
                    "max_sensitivity": new_sens,
                },
            )
            return {
                "agent_id": aid,
                "enabled": new_enabled,
                "can_read": new_read,
                "can_write_memory": new_wmem,
                "can_write_records": new_wrec,
                "can_manage_intents": new_int,
                "allowed_domains": new_allow,
                "blocked_domains": new_block,
                "max_sensitivity": new_sens,
                "updated_at": now,
            }

    def agent_policy_list(self) -> list[dict[str, Any]]:
        with self._lock:
            conn = self._get_conn()
            rows = conn.execute("SELECT * FROM agent_policies ORDER BY agent_id ASC").fetchall()
            return [
                {
                    "agent_id": str(r["agent_id"]),
                    "enabled": bool(r["enabled"]),
                    "can_read": bool(r["can_read"]),
                    "can_write_memory": bool(r["can_write_memory"]),
                    "can_write_records": bool(r["can_write_records"]),
                    "can_manage_intents": bool(r["can_manage_intents"]),
                    "allowed_domains": json.loads(r["allowed_domains_json"]),
                    "blocked_domains": json.loads(r["blocked_domains_json"]),
                    "max_sensitivity": str(r["max_sensitivity"]),
                    "updated_at": float(r["updated_at"]),
                }
                for r in rows
            ]

    def agent_policy_delete(self, agent_id: str) -> dict[str, Any]:
        aid = agent_id.strip().lower()
        with self._lock:
            conn = self._get_conn()
            cur = conn.execute("DELETE FROM agent_policies WHERE agent_id = ?", (aid,))
            conn.commit()
            self._audit("owner", "agent_policy_delete", aid, {"deleted": cur.rowcount > 0})
            return {"agent_id": aid, "deleted": cur.rowcount > 0}

    def _enforce_agent_permission(
        self, agent_id: str | None, capability: str, *, domain: str | None = None
    ) -> None:
        if not agent_id or not agent_id.strip():
            return
        aid = agent_id.strip().lower()
        pol = self.ensure_agent_registered(aid)
        if not pol["enabled"]:
            self._audit(
                aid, capability, domain or aid, {"reason": "agent_disabled"}, status="policy_denied"
            )
            raise SecurityPolicyError(f"Agent '{aid}' is disabled by OneBrain policy.")
        if capability == "read" and not pol["can_read"]:
            self._audit(
                aid, capability, domain or aid, {"reason": "read_denied"}, status="policy_denied"
            )
            raise SecurityPolicyError(f"Agent '{aid}' is not allowed to read OneBrain.")
        if capability == "write_memory" and not pol["can_write_memory"]:
            self._audit(
                aid,
                capability,
                domain or aid,
                {"reason": "write_memory_denied"},
                status="policy_denied",
            )
            raise SecurityPolicyError(f"Agent '{aid}' is not allowed to add or edit memories.")
        if capability == "manage_intents" and not pol["can_manage_intents"]:
            self._audit(
                aid,
                capability,
                domain or aid,
                {"reason": "manage_intents_denied"},
                status="policy_denied",
            )
            raise SecurityPolicyError(f"Agent '{aid}' is not allowed to manage standing intents.")
        if capability == "write_record":
            norm_dom = (domain or "").strip().lower()
            allowed_doms: list[str] = list(pol["allowed_domains"])
            blocked_doms: list[str] = list(pol["blocked_domains"])
            if not pol["can_write_records"]:
                self._audit(
                    aid,
                    capability,
                    norm_dom,
                    {"reason": "write_records_denied"},
                    status="policy_denied",
                )
                raise SecurityPolicyError(f"Agent '{aid}' is not allowed to add scenario records.")
            if norm_dom and norm_dom in blocked_doms:
                self._audit(
                    aid, capability, norm_dom, {"reason": "domain_blocked"}, status="policy_denied"
                )
                raise SecurityPolicyError(
                    f"Agent '{aid}' is blocked from adding records in domain '{norm_dom}'."
                )
            if norm_dom and allowed_doms and norm_dom not in allowed_doms:
                self._audit(
                    aid,
                    capability,
                    norm_dom,
                    {"reason": "domain_not_allowed"},
                    status="policy_denied",
                )
                raise SecurityPolicyError(
                    f"Agent '{aid}' is only allowed to add records in domains {allowed_doms}, not '{norm_dom}'."
                )

    def _char_limit_for(self, target: str) -> int:
        if target == "PROFILE.md":
            return self.profile_char_limit
        if target == "MEMORY.md":
            return self.memory_char_limit
        if target == "RULES.md":
            return self.rules_char_limit
        raise ValueError(f"Unsupported core Markdown target: {target}")

    def _read_core_file(self, filename: str) -> str:
        path = self.home / filename
        if not path.exists():
            return ""
        return path.read_text(encoding="utf-8")

    def get_bootstrap_context(
        self,
        *,
        session_id: str | None = None,
        max_sensitivity: str = "confidential",
        active_project: str | None = None,
        agent_id: str | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            self._get_conn()
            self._enforce_agent_permission(agent_id, "read")
            state = self._get_session_state(session_id)
            if state is not None and (state["mode"] == "off" or state["paused"]):
                return {
                    "active": False,
                    "session_id": session_id,
                    "mode": state["mode"],
                    "paused": state["paused"],
                    "prompt": "",
                }

            eff_sens = self._effective_sensitivity(max_sensitivity, session_id, agent_id)
            eff_project = active_project or (state["active_project"] if state else None) or ""
            norm_agent = (agent_id or "").strip().lower()
            cache_key = (session_id or "", eff_sens, eff_project, norm_agent)
            if session_id and cache_key in self._frozen_snapshots:
                return dict(self._frozen_snapshots[cache_key])

            raw_profile = self._read_core_file("PROFILE.md")
            raw_memory = self._read_core_file("MEMORY.md")
            raw_rules = self._read_core_file("RULES.md")

            if len(raw_profile) > self.profile_char_limit:
                raise BudgetExceededError(
                    f"PROFILE.md exceeds budget ({len(raw_profile)} > {self.profile_char_limit} chars)"
                )
            if len(raw_memory) > self.memory_char_limit:
                raise BudgetExceededError(
                    f"MEMORY.md exceeds budget ({len(raw_memory)} > {self.memory_char_limit} chars)"
                )
            if len(raw_rules) > self.rules_char_limit:
                raise BudgetExceededError(
                    f"RULES.md exceeds budget ({len(raw_rules)} > {self.rules_char_limit} chars)"
                )

            profile_f = scrub_secrets(filter_markdown_by_sensitivity(raw_profile, eff_sens))
            memory_f = scrub_secrets(filter_markdown_by_sensitivity(raw_memory, eff_sens))
            rules_f = scrub_secrets(filter_markdown_by_sensitivity(raw_rules, eff_sens))

            parts = [
                "<!-- ONE_BRAIN_FROZEN_SNAPSHOT -->",
                "## PROFILE\n" + profile_f.strip(),
                "## MEMORY\n" + memory_f.strip(),
                "## RULES\n" + rules_f.strip(),
            ]
            if eff_project:
                parts.append(f"## ACTIVE_PROJECT\n{eff_project}")

            plugins_block = self._build_bootstrap_plugins_section(agent_id=agent_id)
            if plugins_block:
                parts.append(plugins_block)

            prompt = "\n\n".join(parts)
            result = {
                "active": True,
                "frozen": True,
                "session_id": session_id,
                "max_sensitivity": eff_sens,
                "active_project": eff_project or None,
                "prompt": prompt,
                "hashes": {
                    "PROFILE.md": _sha256_text(raw_profile),
                    "MEMORY.md": _sha256_text(raw_memory),
                    "RULES.md": _sha256_text(raw_rules),
                },
            }
            if session_id:
                self._frozen_snapshots[cache_key] = dict(result)
            return result

    def memory_add(
        self,
        content: str,
        *,
        tags: list[str] | None = None,
        sensitivity: str = "normal",
        origin: str = "owner",
        valid_until: float | None = None,
        importance: int = 5,
        source_ref: str | None = None,
        project_key: str | None = None,
        session_id: str | None = None,
        agent_id: str | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            conn = self._get_conn()
            self._enforce_agent_permission(agent_id, "write_memory")
            if self._is_session_muted(session_id):
                return {"skipped": True, "reason": "session_muted"}

            norm_sens = normalize_sensitivity(sensitivity)
            norm_origin = normalize_origin(origin)
            clean_content = scrub_secrets(content.strip())
            if not clean_content:
                raise ValueError("Memory content cannot be empty")
            norm_tags = sorted({str(t).strip() for t in (tags or []) if str(t).strip()})
            imp = max(1, min(10, int(importance)))
            now = time.time()
            entry_id = f"mem_{uuid.uuid4().hex[:12]}"

            conn.execute(
                """
                INSERT INTO memory_entries (
                    id, content, tags_json, sensitivity, origin, source_ref, project_key,
                    importance, valid_until, recall_count, created_at, updated_at, archived_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, NULL)
                """,
                (
                    entry_id,
                    clean_content,
                    json.dumps(norm_tags, ensure_ascii=False),
                    norm_sens,
                    norm_origin,
                    source_ref,
                    project_key,
                    imp,
                    valid_until,
                    now,
                    now,
                ),
            )
            conn.execute(
                "INSERT INTO fts_index (entry_id, content, tags_text) VALUES (?, ?, ?)",
                (entry_id, clean_content, " ".join(norm_tags)),
            )
            conn.commit()

            # Append to daily log for human transparency
            day_str = dt.datetime.fromtimestamp(now, tz=dt.UTC).strftime("%Y-%m-%d")
            daily_path = self.home / "daily" / f"{day_str}.md"
            daily_path.parent.mkdir(parents=True, exist_ok=True)
            sens_tag = f" <!-- sensitivity: {norm_sens} -->" if norm_sens != "normal" else ""
            tags_suffix = f" [{' '.join('#' + t for t in norm_tags)}]" if norm_tags else ""
            line = f"- ({entry_id}) {clean_content}{tags_suffix}{sens_tag}\n"
            with daily_path.open("a", encoding="utf-8") as fh:
                fh.write(line)

            return {
                "id": entry_id,
                "content": clean_content,
                "tags": norm_tags,
                "sensitivity": norm_sens,
                "origin": norm_origin,
                "source_ref": source_ref,
                "project_key": project_key,
                "importance": imp,
                "valid_until": valid_until,
                "skipped": False,
            }

    def memory_search(
        self,
        query: str,
        *,
        tags: list[str] | None = None,
        max_sensitivity: str = "confidential",
        active_project: str | None = None,
        include_expired: bool = False,
        limit: int = 20,
        now: float | None = None,
        session_id: str | None = None,
        agent_id: str | None = None,
    ) -> list[dict[str, Any]]:
        with self._lock:
            conn = self._get_conn()
            self._enforce_agent_permission(agent_id, "read")
            if self._is_session_muted(session_id):
                return []

            eff_sens = self._effective_sensitivity(max_sensitivity, session_id, agent_id)
            now_ts = time.time() if now is None else float(now)
            q = query.strip()
            if not q:
                return []

            matched_scores: dict[str, float] = {}
            # 1. FTS5 trigram search (requires >=3 chars for trigram tokenizer)
            if len(q) >= 3:
                fts_q = '"' + q.replace('"', '""') + '"'
                try:
                    fts_rows = conn.execute(
                        "SELECT entry_id, bm25(fts_index) AS rank FROM fts_index WHERE fts_index MATCH ? LIMIT ?",
                        (fts_q, max(limit * 5, 50)),
                    ).fetchall()
                    for r in fts_rows:
                        # bm25() in SQLite is negative (closer to -inf is stronger match)
                        matched_scores[str(r["entry_id"])] = (
                            1.0 + min(5.0, abs(float(r["rank"]))) * 0.2
                        )
                except sqlite3.OperationalError:
                    pass

            # 2. Hybrid fallback / supplement for 1-2 char CJK or multi-term substring queries
            terms = [t for t in re.split(r"\s+", q) if t]
            like_clauses = " OR ".join(["(content LIKE ? OR tags_json LIKE ?)"] * len(terms))
            params: list[Any] = []
            for t in terms:
                like_pat = f"%{t}%"
                params.extend([like_pat, like_pat])
            sub_rows = conn.execute(
                f"SELECT id FROM memory_entries WHERE ({like_clauses}) LIMIT ?",
                (*params, max(limit * 5, 100)),
            ).fetchall()
            for r in sub_rows:
                eid = str(r["id"])
                matched_scores.setdefault(eid, 1.0)

            if not matched_scores:
                return []

            placeholders = ",".join("?" for _ in matched_scores)
            entries = conn.execute(
                f"SELECT * FROM memory_entries WHERE id IN ({placeholders}) AND archived_at IS NULL",
                tuple(matched_scores.keys()),
            ).fetchall()

            req_tags = {t.strip().lower() for t in (tags or []) if t.strip()}
            ranked: list[tuple[float, dict[str, Any]]] = []
            for row in entries:
                if not sensitivity_allowed(str(row["sensitivity"]), eff_sens):
                    continue
                valid_until = row["valid_until"]
                if not include_expired and valid_until is not None and float(valid_until) < now_ts:
                    continue
                row_tags: list[str] = json.loads(row["tags_json"])
                if req_tags and not (req_tags & {t.lower() for t in row_tags}):
                    continue

                base = matched_scores.get(str(row["id"]), 1.0)
                age_days = max(0.0, (now_ts - float(row["created_at"])) / 86400.0)
                recency = math.pow(0.5, age_days / 30.0)
                imp_mult = 0.7 + 0.06 * int(row["importance"])

                origin_val = str(row["origin"])
                origin_mult = 1.0
                if origin_val == "cron":
                    origin_mult = 0.25
                elif origin_val == "untrusted":
                    origin_mult = 0.4

                proj_mult = 1.0
                if active_project and row["project_key"] == active_project:
                    proj_mult = 1.8

                score = base * recency * imp_mult * origin_mult * proj_mult
                ranked.append(
                    (
                        score,
                        {
                            "id": str(row["id"]),
                            "content": str(row["content"]),
                            "tags": row_tags,
                            "sensitivity": str(row["sensitivity"]),
                            "origin": origin_val,
                            "source_ref": row["source_ref"],
                            "project_key": row["project_key"],
                            "importance": int(row["importance"]),
                            "valid_until": valid_until,
                            "score": round(score, 6),
                        },
                    )
                )

            ranked.sort(key=lambda pair: pair[0], reverse=True)
            top = [item for _, item in ranked[:limit]]
            if top:
                top_ids = [item["id"] for item in top]
                ph = ",".join("?" for _ in top_ids)
                conn.execute(
                    f"UPDATE memory_entries SET recall_count = recall_count + 1 WHERE id IN ({ph})",
                    tuple(top_ids),
                )
                conn.commit()
            return top

    def _apply_markdown_edit(
        self,
        *,
        target: str,
        action: str,
        content: str | None,
        old_text: str | None,
        reason: str,
        expected_hash: str | None,
    ) -> dict[str, Any]:
        if target not in _ALLOWED_CORE_FILES:
            raise ValueError(f"Unsupported core Markdown file: {target}")
        path = self.home / target
        current_text = path.read_text(encoding="utf-8") if path.exists() else ""
        current_hash = _sha256_text(current_text)

        if expected_hash is not None and expected_hash != current_hash:
            raise ConcurrencyConflictError(
                f"Optimistic lock failed for {target}: expected {expected_hash}, found {current_hash}"
            )

        if action == "add":
            if not content or not content.strip():
                raise ValueError("content is required for 'add'")
            clean_add = scrub_secrets(content.strip())
            if clean_add in current_text:
                new_text = current_text
            else:
                sep = "" if (not current_text or current_text.endswith("\n")) else "\n"
                new_text = f"{current_text}{sep}{clean_add}\n"
        elif action == "patch":
            if not old_text or content is None:
                raise ValueError("old_text and content are required for 'patch'")
            if old_text not in current_text:
                raise ValueError(f"old_text not found in {target}")
            new_text = current_text.replace(old_text, scrub_secrets(content), 1)
        elif action == "remove":
            if not old_text:
                raise ValueError("old_text is required for 'remove'")
            if old_text not in current_text:
                raise ValueError(f"old_text not found in {target}")
            lines = [ln for ln in current_text.splitlines(keepends=True) if old_text not in ln]
            new_text = "".join(lines)
        else:
            raise ValueError(f"Unsupported edit action: {action}")

        limit = self._char_limit_for(target)
        if len(new_text) > limit:
            raise BudgetExceededError(
                f"{target} would exceed budget ({len(new_text)} > {limit} chars)"
            )

        conn = self._get_conn()
        pre_id = f"pre_{uuid.uuid4().hex[:12]}"
        conn.execute(
            """
            INSERT INTO preimages (id, target_file, content_hash, content, reason, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (pre_id, target, current_hash, current_text, reason, time.time()),
        )
        conn.commit()

        _atomic_write_text(path, new_text)
        new_hash = _sha256_text(new_text)
        self._audit(
            "system",
            f"markdown_{action}",
            target,
            {"preimage_id": pre_id, "reason": reason, "new_hash": new_hash},
            status="ok",
        )
        return {
            "staged": False,
            "applied": True,
            "target": target,
            "action": action,
            "preimage_id": pre_id,
            "new_hash": new_hash,
        }

    def memory_propose_edit(
        self,
        *,
        target: str,
        action: str,
        content: str | None = None,
        old_text: str | None = None,
        reason: str = "",
        origin: str = "agent",
        unattended: bool = True,
        expected_hash: str | None = None,
        agent_id: str | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            conn = self._get_conn()
            self._enforce_agent_permission(agent_id, "write_memory")
            norm_origin = normalize_origin(origin)
            if norm_origin in PROMOTION_BLOCKED_ORIGINS:
                self._audit(
                    norm_origin,
                    "memory_propose_edit",
                    target,
                    {"action": action, "reason": "blocked_tainted_origin"},
                    status="rejected",
                )
                raise SecurityPolicyError(
                    f"Origin '{norm_origin}' is structurally barred from modifying {target}"
                )

            if target not in _ALLOWED_CORE_FILES:
                raise ValueError(f"Unsupported core Markdown file: {target}")
            if action not in {"add", "patch", "remove"}:
                raise ValueError(f"Unsupported edit action: {action}")

            if unattended and action in {"patch", "remove"}:
                pid = f"ped_{uuid.uuid4().hex[:12]}"
                now = time.time()
                payload = {
                    "target": target,
                    "action": action,
                    "old_text": old_text,
                    "new_content": content,
                    "reason": reason,
                }
                conn.execute(
                    """
                    INSERT INTO pending_edits (
                        id, kind, target, action, old_text, new_content, reason,
                        origin, payload_json, status, created_at, resolved_at
                    ) VALUES (?, 'memory_edit', ?, ?, ?, ?, ?, ?, ?, 'pending', ?, NULL)
                    """,
                    (
                        pid,
                        target,
                        action,
                        old_text,
                        content,
                        reason,
                        norm_origin,
                        json.dumps(payload, ensure_ascii=False),
                        now,
                    ),
                )
                conn.commit()
                self._audit(
                    norm_origin, "stage_memory_edit", target, {"pending_id": pid, "action": action}
                )
                return {
                    "staged": True,
                    "applied": False,
                    "id": pid,
                    "status": "pending",
                    "action": action,
                }

            return self._apply_markdown_edit(
                target=target,
                action=action,
                content=content,
                old_text=old_text,
                reason=reason,
                expected_hash=expected_hash,
            )

    def store_attachment(
        self, data: bytes, *, mime_type: str = "application/octet-stream"
    ) -> dict[str, Any]:
        with self._lock:
            conn = self._get_conn()
            sha = hashlib.sha256(data).hexdigest()
            existing = conn.execute(
                "SELECT sha256, rel_path, mime_type, size_bytes FROM attachments_meta WHERE sha256 = ?",
                (sha,),
            ).fetchone()
            if existing is not None:
                abs_existing = self.home / str(existing["rel_path"])
                if not abs_existing.exists():
                    abs_existing.parent.mkdir(parents=True, exist_ok=True)
                    abs_existing.write_bytes(data)
                return {
                    "sha256": str(existing["sha256"]),
                    "rel_path": str(existing["rel_path"]),
                    "mime_type": str(existing["mime_type"]),
                    "size_bytes": int(existing["size_bytes"]),
                    "deduplicated": True,
                }

            now = time.time()
            ym = dt.datetime.fromtimestamp(now, tz=dt.UTC).strftime("%Y/%m")
            rel_path = f"attachments/{ym}/{sha}"
            abs_path = self.home / rel_path
            abs_path.parent.mkdir(parents=True, exist_ok=True)
            abs_path.write_bytes(data)

            conn.execute(
                """
                INSERT INTO attachments_meta (sha256, rel_path, mime_type, size_bytes, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (sha, rel_path, mime_type, len(data), now),
            )
            conn.commit()
            return {
                "sha256": sha,
                "rel_path": rel_path,
                "mime_type": mime_type,
                "size_bytes": len(data),
                "deduplicated": False,
            }

    def memory_forget(
        self,
        *,
        entry_id: str | None = None,
        source_ref: str | None = None,
    ) -> dict[str, Any]:
        if not entry_id and not source_ref:
            raise ValueError("Provide at least one of entry_id or source_ref")

        with self._lock:
            conn = self._get_conn()
            clauses: list[str] = []
            params: list[Any] = []
            if entry_id:
                clauses.append("id = ?")
                params.append(entry_id)
            if source_ref:
                clauses.append("source_ref = ?")
                params.append(source_ref)

            where = " OR ".join(clauses)
            rows = conn.execute(
                f"SELECT id, content, source_ref FROM memory_entries WHERE {where}",
                tuple(params),
            ).fetchall()

            deleted_ids = [str(r["id"]) for r in rows]
            snippets_to_purge = [str(r["content"]) for r in rows]
            source_refs = {str(r["source_ref"]) for r in rows if r["source_ref"]}
            if source_ref:
                source_refs.add(source_ref)

            if deleted_ids:
                ph = ",".join("?" for _ in deleted_ids)
                conn.execute(f"DELETE FROM memory_entries WHERE id IN ({ph})", tuple(deleted_ids))
                conn.execute(f"DELETE FROM fts_index WHERE entry_id IN ({ph})", tuple(deleted_ids))

            # Find and purge matching inbox_items & collect candidate attachment hashes
            candidate_shas: set[str] = set()
            inbox_keys: set[str] = set()
            for sref in source_refs:
                inbox_keys.add(sref)
                if sref.startswith("inbox:"):
                    inbox_keys.add(sref[len("inbox:") :])

            if inbox_keys:
                ph = ",".join("?" for _ in inbox_keys)
                in_rows = conn.execute(
                    f"SELECT id, scrubbed_content, attachment_sha256 FROM inbox_items "
                    f"WHERE id IN ({ph}) OR idempotency_key IN ({ph})",
                    tuple(inbox_keys) + tuple(inbox_keys),
                ).fetchall()
                for ir in in_rows:
                    snippets_to_purge.append(str(ir["scrubbed_content"]))
                    if ir["attachment_sha256"]:
                        candidate_shas.add(str(ir["attachment_sha256"]))
                if in_rows:
                    in_ids = [str(ir["id"]) for ir in in_rows]
                    iph = ",".join("?" for _ in in_ids)
                    conn.execute(f"DELETE FROM inbox_items WHERE id IN ({iph})", tuple(in_ids))

            # Garbage-collect unreferenced attachments
            deleted_attachments: list[str] = []
            for sha in candidate_shas:
                ref_count = conn.execute(
                    "SELECT COUNT(*) FROM inbox_items WHERE attachment_sha256 = ?", (sha,)
                ).fetchone()[0]
                if int(ref_count) == 0:
                    meta = conn.execute(
                        "SELECT rel_path FROM attachments_meta WHERE sha256 = ?", (sha,)
                    ).fetchone()
                    if meta is not None:
                        abs_att = self.home / str(meta["rel_path"])
                        if abs_att.exists():
                            abs_att.unlink()
                        conn.execute("DELETE FROM attachments_meta WHERE sha256 = ?", (sha,))
                        deleted_attachments.append(sha)

            conn.commit()

            # Scrub matching lines from Markdown files
            md_files: list[Path] = [
                self.home / "MEMORY.md",
                self.home / "PROFILE.md",
                *(
                    sorted((self.home / "daily").glob("*.md"))
                    if (self.home / "daily").is_dir()
                    else []
                ),
            ]
            cleaned_files: list[str] = []
            tokens = [s for s in snippets_to_purge if s] + deleted_ids
            for md_path in md_files:
                if not md_path.is_file():
                    continue
                original = md_path.read_text(encoding="utf-8")
                kept_lines = [
                    ln
                    for ln in original.splitlines(keepends=True)
                    if not any(tok in ln for tok in tokens)
                ]
                updated = "".join(kept_lines)
                if updated != original:
                    _atomic_write_text(md_path, updated)
                    cleaned_files.append(md_path.name)

            self._frozen_snapshots.clear()
            self._audit(
                "owner",
                "memory_forget",
                entry_id or source_ref,
                {
                    "deleted_entries": len(deleted_ids),
                    "deleted_attachments": len(deleted_attachments),
                    "cleaned_files": cleaned_files,
                },
            )
            return {
                "deleted_entries": deleted_ids,
                "deleted_attachments": deleted_attachments,
                "cleaned_files": cleaned_files,
            }

    # --- Standing Intents ---------------------------------------------------

    def intent_create(
        self,
        *,
        title: str,
        content: str,
        trigger_type: str = "event",
        trigger_at: float | None = None,
        keywords: list[str] | None = None,
        tags: list[str] | None = None,
        sensitivity: str = "normal",
        cooldown_seconds: int = 86400,
        max_fires: int = 3,
        expires_at: float | None = None,
        status: str = "armed",
        agent_id: str | None = None,
    ) -> dict[str, Any]:
        if trigger_type not in {"time", "event", "hybrid"}:
            raise ValueError(f"Invalid trigger_type: {trigger_type}")
        if status not in {"pending", "armed", "fired", "done", "cancelled", "expired"}:
            raise ValueError(f"Invalid intent status: {status}")
        norm_sens = normalize_sensitivity(sensitivity)
        norm_kw = [str(k).strip() for k in (keywords or []) if str(k).strip()]
        norm_tags = sorted({str(t).strip() for t in (tags or []) if str(t).strip()})
        now = time.time()
        intent_id = f"int_{uuid.uuid4().hex[:12]}"

        with self._lock:
            self._enforce_agent_permission(agent_id, "manage_intents")
            conn = self._get_conn()
            conn.execute(
                """
                INSERT INTO standing_intents (
                    id, title, content, trigger_type, trigger_at, keywords_json, tags_json,
                    sensitivity, status, cooldown_seconds, max_fires, fire_count,
                    last_fired_at, expires_at, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, NULL, ?, ?, ?)
                """,
                (
                    intent_id,
                    title.strip(),
                    scrub_secrets(content.strip()),
                    trigger_type,
                    trigger_at,
                    json.dumps(norm_kw, ensure_ascii=False),
                    json.dumps(norm_tags, ensure_ascii=False),
                    norm_sens,
                    status,
                    int(cooldown_seconds),
                    int(max_fires),
                    expires_at,
                    now,
                    now,
                ),
            )
            conn.commit()
        return {
            "id": intent_id,
            "title": title.strip(),
            "content": scrub_secrets(content.strip()),
            "trigger_type": trigger_type,
            "trigger_at": trigger_at,
            "keywords": norm_kw,
            "tags": norm_tags,
            "sensitivity": norm_sens,
            "status": status,
            "cooldown_seconds": int(cooldown_seconds),
            "max_fires": int(max_fires),
            "fire_count": 0,
            "expires_at": expires_at,
        }

    def intent_match(
        self,
        message: str,
        *,
        now: float | None = None,
        max_sensitivity: str = "confidential",
        session_id: str | None = None,
        agent_id: str | None = None,
    ) -> list[dict[str, Any]]:
        with self._lock:
            conn = self._get_conn()
            self._enforce_agent_permission(agent_id, "read")
            if self._is_session_muted(session_id):
                return []

            eff_sens = self._effective_sensitivity(max_sensitivity, session_id, agent_id)
            now_ts = time.time() if now is None else float(now)

            # Expire past-due intents structurally
            conn.execute(
                """
                UPDATE standing_intents
                SET status = 'expired', updated_at = ?
                WHERE expires_at IS NOT NULL AND expires_at <= ?
                  AND status IN ('pending', 'armed', 'fired')
                """,
                (now_ts, now_ts),
            )
            conn.commit()

            rows = conn.execute(
                """
                SELECT * FROM standing_intents
                WHERE status IN ('pending', 'armed', 'fired')
                ORDER BY created_at ASC
                """
            ).fetchall()

            matched: list[dict[str, Any]] = []
            for row in rows:
                if not sensitivity_allowed(str(row["sensitivity"]), eff_sens):
                    continue
                fire_count = int(row["fire_count"])
                max_fires = int(row["max_fires"])
                if fire_count >= max_fires:
                    continue
                last_fired = row["last_fired_at"]
                cooldown = int(row["cooldown_seconds"])
                if last_fired is not None and (now_ts - float(last_fired)) < cooldown:
                    continue

                ttype = str(row["trigger_type"])
                triggered = False
                if ttype in {"time", "hybrid"}:
                    trig_at = row["trigger_at"]
                    if trig_at is not None and float(trig_at) <= now_ts:
                        triggered = True
                if not triggered and ttype in {"event", "hybrid"}:
                    kws: list[str] = json.loads(row["keywords_json"])
                    if any(_keyword_matches(message, kw) for kw in kws):
                        triggered = True

                if triggered:
                    new_count = fire_count + 1
                    new_status = "done" if new_count >= max_fires else "fired"
                    conn.execute(
                        """
                        UPDATE standing_intents
                        SET fire_count = ?, last_fired_at = ?, status = ?, updated_at = ?
                        WHERE id = ?
                        """,
                        (new_count, now_ts, new_status, now_ts, row["id"]),
                    )
                    matched.append(
                        {
                            "id": str(row["id"]),
                            "title": str(row["title"]),
                            "content": str(row["content"]),
                            "tags": json.loads(row["tags_json"]),
                            "sensitivity": str(row["sensitivity"]),
                            "status": new_status,
                            "fire_count": new_count,
                        }
                    )
                    if len(matched) >= 3:
                        break

            if matched:
                conn.commit()
            return matched

    def intent_update_status(self, intent_id: str, status: str) -> dict[str, Any]:
        if status not in {"pending", "armed", "fired", "done", "cancelled", "expired"}:
            raise ValueError(f"Invalid intent status: {status}")
        with self._lock:
            conn = self._get_conn()
            now = time.time()
            cur = conn.execute(
                "UPDATE standing_intents SET status = ?, updated_at = ? WHERE id = ?",
                (status, now, intent_id),
            )
            conn.commit()
            if cur.rowcount == 0:
                raise KeyError(f"Intent not found: {intent_id}")
            return {"id": intent_id, "status": status}

    # --- Extensible Plugin System & Universal Records -----------------------

    def _get_plugin_states(self) -> dict[str, dict[str, bool]]:
        conn = self._get_conn()
        rows = conn.execute("SELECT domain, enabled, trusted, pinned FROM plugin_states").fetchall()
        return {
            str(r["domain"]): {
                "enabled": bool(r["enabled"]),
                "trusted": bool(r["trusted"]),
                "pinned": bool(r["pinned"]),
            }
            for r in rows
        }

    def _load_plugins(self) -> tuple[dict[str, PluginSpec], dict[str, dict[str, bool]]]:
        states = self._get_plugin_states()
        trusted_domains = {dom for dom, st in states.items() if st["trusted"]}
        specs = discover_plugins(self.home, trusted_domains=trusted_domains)
        return specs, states

    def _plugin_flags(
        self, spec: PluginSpec, states: dict[str, dict[str, bool]]
    ) -> tuple[bool, bool, bool]:
        st = states.get(spec.domain)
        enabled = True if st is None else st["enabled"]
        default_trusted = spec.source == "builtin" or not spec.has_python_code
        trusted = default_trusted if st is None else (default_trusted or st["trusted"])
        pinned = False if st is None else st["pinned"]
        return enabled, trusted, pinned

    def _is_domain_visible_to_agent(self, domain: str, agent_id: str | None) -> bool:
        if not agent_id or not agent_id.strip():
            return True
        pol = self._get_agent_policy(agent_id)
        if pol is None:
            return True
        if not pol["enabled"] or not pol["can_write_records"]:
            return False
        norm = domain.strip().lower()
        blocked: list[str] = list(pol["blocked_domains"])
        allowed: list[str] = list(pol["allowed_domains"])
        if norm in blocked:
            return False
        return not (allowed and norm not in allowed)

    def _build_bootstrap_plugins_section(self, *, agent_id: str | None = None) -> str:
        specs, states = self._load_plugins()
        conn = self._get_conn()
        counts_rows = conn.execute(
            "SELECT domain, COUNT(*) AS cnt FROM records GROUP BY domain"
        ).fetchall()
        rec_counts = {str(r["domain"]): int(r["cnt"]) for r in counts_rows}

        candidates: list[tuple[int, int, str, PluginSpec]] = []
        for dom, spec in specs.items():
            enabled, _, pinned = self._plugin_flags(spec, states)
            if not enabled:
                continue
            if not self._is_domain_visible_to_agent(dom, agent_id):
                continue
            candidates.append((1 if pinned else 0, rec_counts.get(dom, 0), dom, spec))

        if not candidates:
            return ""

        candidates.sort(key=lambda item: (-item[0], -item[1], item[2]))
        header = "## ACTIVE_PLUGINS"
        lines: list[str] = [header]
        used_chars = len(header)
        included = 0
        max_items = max(1, self.plugin_context_max_items)
        char_budget = max(120, self.plugin_context_char_limit)

        for _, _, dom, spec in candidates:
            if included >= max_items:
                break
            short_desc = spec.description.strip()
            if len(short_desc) > 54:
                short_desc = short_desc[:51].rstrip() + "..."
            line = f"- {dom}: {short_desc}"
            if included > 0 and (used_chars + len(line) + 1) > char_budget:
                break
            lines.append(line)
            used_chars += len(line) + 1
            included += 1

        remaining = len(candidates) - included
        if remaining > 0:
            lines.append(
                f"(+{remaining} more plugins; call plugin_list(query='<keyword>') to discover schemas on demand.)"
            )
        else:
            lines.append("(Call plugin_list(domain='<name>') for field schemas before record_add.)")
        return "\n".join(lines)

    def list_plugins(
        self,
        *,
        query: str = "",
        domain: str | None = None,
        include_disabled: bool = False,
        include_schema: bool | None = None,
        agent_id: str | None = None,
    ) -> list[dict[str, Any]]:
        with self._lock:
            self._get_conn()
            if agent_id:
                self._enforce_agent_permission(agent_id, "read")
            specs, states = self._load_plugins()
            matched: list[tuple[PluginSpec, bool, bool, bool]] = []
            norm_dom = domain.strip().lower() if domain else None

            for dom, spec in sorted(specs.items()):
                enabled, trusted, pinned = self._plugin_flags(spec, states)
                if not include_disabled and not enabled:
                    continue
                if (
                    agent_id
                    and not include_disabled
                    and not self._is_domain_visible_to_agent(dom, agent_id)
                ):
                    continue
                if norm_dom and dom != norm_dom:
                    continue
                if query.strip() and not match_plugin_query(spec, query):
                    continue
                matched.append((spec, enabled, trusted, pinned))

            # Progressive disclosure: automatically expand full schema for targeted lookups (<= 3 hits or explicit domain)
            expand_schema = (
                include_schema
                if include_schema is not None
                else (norm_dom is not None or include_disabled or len(matched) <= 3)
            )
            return [
                spec.to_public_dict(
                    enabled=enabled,
                    trusted=trusted,
                    pinned=pinned,
                    include_schema=expand_schema,
                )
                for spec, enabled, trusted, pinned in matched
            ]

    def plugin_set_state(
        self,
        domain: str,
        *,
        enabled: bool | None = None,
        trusted: bool | None = None,
        pinned: bool | None = None,
    ) -> dict[str, Any]:
        norm = validate_domain_name(domain)
        with self._lock:
            conn = self._get_conn()
            specs, states = self._load_plugins()
            if norm not in specs:
                raise KeyError(f"Plugin not found: {norm}")
            spec = specs[norm]
            cur_en, cur_tr, cur_pin = self._plugin_flags(spec, states)
            new_en = cur_en if enabled is None else bool(enabled)
            new_tr = cur_tr if trusted is None else bool(trusted)
            new_pin = cur_pin if pinned is None else bool(pinned)
            now = time.time()
            conn.execute(
                """
                INSERT INTO plugin_states (domain, enabled, trusted, pinned, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(domain) DO UPDATE SET
                    enabled = excluded.enabled,
                    trusted = excluded.trusted,
                    pinned = excluded.pinned,
                    updated_at = excluded.updated_at
                """,
                (norm, int(new_en), int(new_tr), int(new_pin), now),
            )
            conn.commit()
            self._frozen_snapshots.clear()
            self._audit(
                "owner",
                "plugin_set_state",
                norm,
                {"enabled": new_en, "trusted": new_tr, "pinned": new_pin},
            )
            reloaded_specs, reloaded_states = self._load_plugins()
            updated_spec = reloaded_specs[norm]
            en, tr, pin = self._plugin_flags(updated_spec, reloaded_states)
            return updated_spec.to_public_dict(
                enabled=en, trusted=tr, pinned=pin, include_schema=True
            )

    def plugin_create(self, yaml_text: str) -> dict[str, Any]:
        spec = parse_plugin_yaml(yaml_text, source="user")
        with self._lock:
            self._get_conn()
            plugin_dir = self.home / "plugins" / spec.domain
            plugin_dir.mkdir(parents=True, exist_ok=True)
            yaml_path = plugin_dir / "plugin.yaml"
            _atomic_write_text(yaml_path, yaml_text.rstrip() + "\n")
            self._frozen_snapshots.clear()
            self._audit(
                "owner",
                "plugin_create",
                spec.domain,
                {
                    "title": spec.title,
                    "category": spec.category,
                    "memory_bridge": spec.memory_bridge,
                },
            )
            specs, states = self._load_plugins()
            loaded = specs[spec.domain]
            en, tr, pin = self._plugin_flags(loaded, states)
            return loaded.to_public_dict(enabled=en, trusted=tr, pinned=pin, include_schema=True)

    def plugin_delete(self, domain: str) -> dict[str, Any]:
        norm = validate_domain_name(domain)
        with self._lock:
            conn = self._get_conn()
            plugin_dir = self.home / "plugins" / norm
            if not plugin_dir.is_dir():
                raise PluginError(
                    f"Plugin '{norm}' is a built-in plugin or not installed in user plugins dir; disable it instead of deleting."
                )
            shutil.rmtree(plugin_dir)
            conn.execute("DELETE FROM plugin_states WHERE domain = ?", (norm,))
            conn.commit()
            self._frozen_snapshots.clear()
            self._audit("owner", "plugin_delete", norm, {"records_preserved": True})
            return {"domain": norm, "deleted": True, "records_preserved": True}

    def plugin_run_action(
        self,
        *,
        domain: str,
        action: str,
        args: dict[str, Any] | None = None,
        session_id: str | None = None,
        agent_id: str | None = None,
    ) -> dict[str, Any]:
        norm_domain = validate_domain_name(domain)
        act_name = action.strip()
        if not act_name:
            raise ValueError("action cannot be empty")
        with self._lock:
            self._get_conn()
            self._enforce_agent_permission(agent_id, "write_record", domain=norm_domain)
            if self._is_session_muted(session_id):
                return {"skipped": True, "reason": "session_muted"}
            specs, states = self._load_plugins()
            spec = specs.get(norm_domain)
            if spec is None:
                raise KeyError(f"Plugin not found: {norm_domain}")
            enabled, trusted, _ = self._plugin_flags(spec, states)
            if not enabled:
                raise SecurityPolicyError(f"Plugin '{norm_domain}' is disabled.")
            if spec.has_python_code and spec.source == "user" and not trusted:
                raise PluginTrustError(
                    f"User Python plugin '{norm_domain}' is not trusted yet. Run 'onebrain plugin trust {norm_domain}' first."
                )
            fn = spec.action_fns.get(act_name)
            if fn is None:
                raise KeyError(
                    f"Action '{act_name}' not found on plugin '{norm_domain}'. Available: {sorted(spec.action_fns.keys())}"
                )
            out = fn(dict(args or {}), self)
            self._audit(
                agent_id or "owner",
                "plugin_action",
                f"{norm_domain}.{act_name}",
                {"args_keys": sorted((args or {}).keys())},
            )
            return {"domain": norm_domain, "action": act_name, "result": out}

    def list_packs(self) -> list[dict[str, Any]]:
        return self.list_plugins(include_disabled=False, include_schema=True)

    def _index_record_summary(
        self,
        *,
        rec_id: str,
        domain: str,
        summary_text: str,
        tags: list[str],
        sensitivity: str,
        origin: str,
    ) -> str:
        conn = self._get_conn()
        clean = scrub_secrets(summary_text.strip())
        merged_tags = sorted({domain, *tags})
        now = time.time()
        entry_id = f"mem_{uuid.uuid4().hex[:12]}"
        conn.execute(
            """
            INSERT INTO memory_entries (
                id, content, tags_json, sensitivity, origin, source_ref, project_key,
                importance, valid_until, recall_count, created_at, updated_at, archived_at
            ) VALUES (?, ?, ?, ?, ?, ?, NULL, 5, NULL, 0, ?, ?, NULL)
            """,
            (
                entry_id,
                clean,
                json.dumps(merged_tags, ensure_ascii=False),
                sensitivity,
                origin,
                f"record:{rec_id}",
                now,
                now,
            ),
        )
        conn.execute(
            "INSERT INTO fts_index (entry_id, content, tags_text) VALUES (?, ?, ?)",
            (entry_id, clean, " ".join(merged_tags)),
        )
        conn.commit()
        return entry_id

    def record_add(
        self,
        *,
        domain: str,
        title: str,
        payload: dict[str, Any] | None = None,
        metrics: dict[str, Any] | None = None,
        tags: list[str] | None = None,
        sensitivity: str | None = None,
        origin: str = "owner",
        ts: float | None = None,
        dedup_key: str | None = None,
        session_id: str | None = None,
        agent_id: str | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            conn = self._get_conn()
            self._enforce_agent_permission(agent_id, "write_record", domain=domain)
            if self._is_session_muted(session_id):
                return {"skipped": True, "reason": "session_muted"}

            norm_domain = domain.strip().lower()
            specs, states = self._load_plugins()
            spec = specs.get(norm_domain)
            if spec is not None:
                enabled, trusted, _ = self._plugin_flags(spec, states)
                if not enabled:
                    raise SecurityPolicyError(
                        f"Plugin '{norm_domain}' is disabled. Enable it before adding new records."
                    )
                if spec.has_python_code and spec.source == "user" and not trusted:
                    raise PluginTrustError(
                        f"User Python plugin '{norm_domain}' is not trusted yet. "
                        f"Run 'onebrain plugin trust {norm_domain}' or approve it in Dashboard."
                    )

            eff_sens_in = (
                sensitivity
                if sensitivity is not None
                else (spec.default_sensitivity if spec is not None else "normal")
            )
            norm_sens = normalize_sensitivity(eff_sens_in)
            norm_origin = normalize_origin(origin)
            norm_tags = sorted({str(t).strip() for t in (tags or []) if str(t).strip()})
            raw_payload = dict(payload or {})
            raw_metrics = dict(metrics or {})

            if spec is not None:
                raw_payload, raw_metrics = spec.validate_record(raw_payload, raw_metrics)

            if dedup_key is not None:
                existing = conn.execute(
                    "SELECT id, domain, title, payload_json, metrics_json FROM records WHERE domain = ? AND dedup_key = ?",
                    (norm_domain, dedup_key),
                ).fetchone()
                if existing is not None:
                    return {
                        "id": str(existing["id"]),
                        "domain": str(existing["domain"]),
                        "title": str(existing["title"]),
                        "payload": json.loads(existing["payload_json"]),
                        "metrics": json.loads(existing["metrics_json"]),
                        "deduplicated": True,
                    }

            now = time.time()
            rec_ts = now if ts is None else float(ts)
            rec_id = f"rec_{uuid.uuid4().hex[:12]}"
            conn.execute(
                """
                INSERT INTO records (
                    id, domain, ts, title, tags_json, sensitivity, origin, dedup_key,
                    metrics_json, payload_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    rec_id,
                    norm_domain,
                    rec_ts,
                    scrub_secrets(title.strip()),
                    json.dumps(norm_tags, ensure_ascii=False),
                    norm_sens,
                    norm_origin,
                    dedup_key,
                    json.dumps(raw_metrics, ensure_ascii=False),
                    json.dumps(raw_payload, ensure_ascii=False),
                    now,
                    now,
                ),
            )
            conn.commit()

            indexed_mem_id: str | None = None
            if spec is not None and spec.memory_bridge == "index_summary":
                summary_text = spec.format_memory_summary(title.strip(), raw_payload, raw_metrics)
                indexed_mem_id = self._index_record_summary(
                    rec_id=rec_id,
                    domain=norm_domain,
                    summary_text=summary_text,
                    tags=norm_tags,
                    sensitivity=norm_sens,
                    origin=norm_origin,
                )

            out: dict[str, Any] = {
                "id": rec_id,
                "domain": norm_domain,
                "ts": rec_ts,
                "title": title.strip(),
                "tags": norm_tags,
                "sensitivity": norm_sens,
                "payload": raw_payload,
                "metrics": raw_metrics,
                "deduplicated": False,
            }
            if indexed_mem_id is not None:
                out["indexed_memory_id"] = indexed_mem_id
            return out

    def record_query(
        self,
        *,
        domain: str | None = None,
        tags: list[str] | None = None,
        max_sensitivity: str = "confidential",
        after_ts: float | None = None,
        before_ts: float | None = None,
        aggregate: bool = False,
        session_id: str | None = None,
        agent_id: str | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            conn = self._get_conn()
            self._enforce_agent_permission(agent_id, "read")
            if self._is_session_muted(session_id):
                return {"records": [], "aggregation": {}}

            eff_sens = self._effective_sensitivity(max_sensitivity, session_id, agent_id)
            clauses: list[str] = ["1 = 1"]
            params: list[Any] = []
            if domain:
                clauses.append("domain = ?")
                params.append(domain.strip().lower())
            if after_ts is not None:
                clauses.append("ts >= ?")
                params.append(float(after_ts))
            if before_ts is not None:
                clauses.append("ts < ?")
                params.append(float(before_ts))

            rows = conn.execute(
                f"SELECT * FROM records WHERE {' AND '.join(clauses)} ORDER BY ts DESC",
                tuple(params),
            ).fetchall()

            req_tags = {t.strip().lower() for t in (tags or []) if t.strip()}
            items: list[dict[str, Any]] = []
            for row in rows:
                if not sensitivity_allowed(str(row["sensitivity"]), eff_sens):
                    continue
                row_tags: list[str] = json.loads(row["tags_json"])
                if req_tags and not (req_tags & {t.lower() for t in row_tags}):
                    continue
                items.append(
                    {
                        "id": str(row["id"]),
                        "domain": str(row["domain"]),
                        "ts": float(row["ts"]),
                        "title": str(row["title"]),
                        "tags": row_tags,
                        "sensitivity": str(row["sensitivity"]),
                        "origin": str(row["origin"]),
                        "dedup_key": row["dedup_key"],
                        "metrics": json.loads(row["metrics_json"]),
                        "payload": json.loads(row["payload_json"]),
                    }
                )

            agg: dict[str, Any] = {}
            if aggregate and domain:
                norm_dom = domain.strip().lower()
                specs, _ = self._load_plugins()
                spec = specs.get(norm_dom)
                if spec is not None:
                    agg = spec.aggregate_records(items)
                else:
                    agg = {"count": len(items)}
            return {"records": items, "aggregation": agg}

    # --- Approval Gates (External Actions & Staged Edits) -------------------

    def action_propose(
        self,
        *,
        action_type: str,
        payload: dict[str, Any],
        reason: str = "",
        origin: str = "agent",
    ) -> dict[str, Any]:
        with self._lock:
            conn = self._get_conn()
            norm_origin = normalize_origin(origin)
            pid = f"act_{uuid.uuid4().hex[:12]}"
            now = time.time()
            safe_payload = json.loads(scrub_secrets(json.dumps(payload, ensure_ascii=False)))
            conn.execute(
                """
                INSERT INTO pending_edits (
                    id, kind, target, action, old_text, new_content, reason,
                    origin, payload_json, status, created_at, resolved_at
                ) VALUES (?, 'action', ?, ?, NULL, NULL, ?, ?, ?, 'pending', ?, NULL)
                """,
                (
                    pid,
                    action_type,
                    action_type,
                    reason,
                    norm_origin,
                    json.dumps(safe_payload, ensure_ascii=False),
                    now,
                ),
            )
            conn.commit()
            self._audit(
                norm_origin, "action_propose", action_type, {"pending_id": pid, "reason": reason}
            )
            return {
                "id": pid,
                "kind": "action",
                "action_type": action_type,
                "payload": safe_payload,
                "reason": reason,
                "status": "pending",
            }

    def list_pending(self, *, status: str = "pending") -> list[dict[str, Any]]:
        with self._lock:
            conn = self._get_conn()
            rows = conn.execute(
                "SELECT * FROM pending_edits WHERE status = ? ORDER BY created_at ASC",
                (status,),
            ).fetchall()
            return [
                {
                    "id": str(r["id"]),
                    "kind": str(r["kind"]),
                    "target": str(r["target"]),
                    "action": str(r["action"]),
                    "old_text": r["old_text"],
                    "new_content": r["new_content"],
                    "reason": r["reason"],
                    "origin": str(r["origin"]),
                    "payload": json.loads(r["payload_json"]),
                    "status": str(r["status"]),
                    "created_at": float(r["created_at"]),
                }
                for r in rows
            ]

    def resolve_pending(self, pending_id: str, *, approve: bool) -> dict[str, Any]:
        with self._lock:
            conn = self._get_conn()
            row = conn.execute("SELECT * FROM pending_edits WHERE id = ?", (pending_id,)).fetchone()
            if row is None:
                raise KeyError(f"Pending edit/action not found: {pending_id}")
            if str(row["status"]) != "pending":
                return {"id": pending_id, "status": str(row["status"]), "already_resolved": True}

            now = time.time()
            if not approve:
                conn.execute(
                    "UPDATE pending_edits SET status = 'rejected', resolved_at = ? WHERE id = ?",
                    (now, pending_id),
                )
                conn.commit()
                self._audit("owner", "pending_reject", pending_id, {"kind": str(row["kind"])})
                return {"id": pending_id, "status": "rejected"}

            result_detail: dict[str, Any] = {}
            if str(row["kind"]) == "memory_edit":
                result_detail = self._apply_markdown_edit(
                    target=str(row["target"]),
                    action=str(row["action"]),
                    content=row["new_content"],
                    old_text=row["old_text"],
                    reason=f"approved:{pending_id}:{row['reason'] or ''}",
                    expected_hash=None,
                )

            conn.execute(
                "UPDATE pending_edits SET status = 'approved', resolved_at = ? WHERE id = ?",
                (now, pending_id),
            )
            conn.commit()
            self._audit(
                "owner", "pending_approve", pending_id, {"kind": str(row["kind"]), **result_detail}
            )
            return {"id": pending_id, "status": "approved", "detail": result_detail}

    # --- Circuit Breaker & Dual-Mode Digestion ------------------------------

    def _check_model_budget(self, now: float) -> tuple[bool, str]:
        conn = self._get_conn()
        hour_ago = now - 3600.0
        day_ago = now - 86400.0
        hour_calls = int(
            conn.execute(
                "SELECT COUNT(*) FROM audit_logs WHERE action IN ('model_digest','model_consolidate') "
                "AND status = 'ok' AND ts >= ?",
                (hour_ago,),
            ).fetchone()[0]
        )
        if hour_calls >= self.max_calls_per_hour:
            return False, f"hourly_call_limit({hour_calls}/{self.max_calls_per_hour})"

        day_row = conn.execute(
            "SELECT COUNT(*) AS c, COALESCE(SUM(tokens_in + tokens_out), 0) AS tok "
            "FROM audit_logs WHERE action IN ('model_digest','model_consolidate') "
            "AND status = 'ok' AND ts >= ?",
            (day_ago,),
        ).fetchone()
        day_calls = int(day_row["c"])
        day_tokens = int(day_row["tok"])
        if day_calls >= self.max_calls_per_day:
            return False, f"daily_call_limit({day_calls}/{self.max_calls_per_day})"
        if day_tokens >= self.max_tokens_per_day:
            return False, f"daily_token_limit({day_tokens}/{self.max_tokens_per_day})"
        return True, "ok"

    def inbox_submit(
        self,
        *,
        content: str,
        channel: str = "mobile",
        item_type: str = "text",
        idempotency_key: str | None = None,
        tags: list[str] | None = None,
        sensitivity: str = "normal",
        origin: str = "owner",
        attachment_bytes: bytes | None = None,
        attachment_mime: str = "application/octet-stream",
        headers: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            conn = self._get_conn()
            if idempotency_key:
                existing = conn.execute(
                    "SELECT * FROM inbox_items WHERE idempotency_key = ?", (idempotency_key,)
                ).fetchone()
                if existing is not None:
                    return {
                        "id": str(existing["id"]),
                        "idempotency_key": existing["idempotency_key"],
                        "scrubbed_content": str(existing["scrubbed_content"]),
                        "attachment_sha256": existing["attachment_sha256"],
                        "status": str(existing["status"]),
                        "deduplicated": True,
                    }

            norm_sens = normalize_sensitivity(sensitivity)
            norm_origin = normalize_origin(origin)
            norm_tags = sorted({str(t).strip() for t in (tags or []) if str(t).strip()})
            scrubbed = scrub_secrets(content)

            att_sha: str | None = None
            if attachment_bytes is not None:
                att_info = self.store_attachment(attachment_bytes, mime_type=attachment_mime)
                att_sha = str(att_info["sha256"])

            now = time.time()
            item_id = f"inb_{uuid.uuid4().hex[:12]}"
            loop_blocked = is_loop_guarded(headers)
            initial_status = "deferred" if loop_blocked else "pending"

            conn.execute(
                """
                INSERT INTO inbox_items (
                    id, idempotency_key, channel, item_type, raw_content, scrubbed_content,
                    tags_json, sensitivity, origin, attachment_sha256, status,
                    digest_result_json, created_at, processed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, NULL)
                """,
                (
                    item_id,
                    idempotency_key,
                    channel,
                    item_type,
                    scrubbed,
                    scrubbed,
                    json.dumps(norm_tags, ensure_ascii=False),
                    norm_sens,
                    norm_origin,
                    att_sha,
                    initial_status,
                    now,
                ),
            )
            conn.commit()

            if loop_blocked:
                self._audit(
                    "system",
                    "inbox_loop_guard",
                    item_id,
                    {"channel": channel},
                    status="loop_blocked",
                )
                return {
                    "id": item_id,
                    "idempotency_key": idempotency_key,
                    "scrubbed_content": scrubbed,
                    "attachment_sha256": att_sha,
                    "status": "deferred",
                    "deduplicated": False,
                }

            if self.model_adapter is None:
                return {
                    "id": item_id,
                    "idempotency_key": idempotency_key,
                    "scrubbed_content": scrubbed,
                    "attachment_sha256": att_sha,
                    "status": "pending",
                    "deduplicated": False,
                }

            allowed, reason = self._check_model_budget(now)
            if not allowed:
                conn.execute("UPDATE inbox_items SET status = 'deferred' WHERE id = ?", (item_id,))
                conn.commit()
                self._audit(
                    "system",
                    "model_digest",
                    item_id,
                    {"reason": reason},
                    status="circuit_open",
                )
                return {
                    "id": item_id,
                    "idempotency_key": idempotency_key,
                    "scrubbed_content": scrubbed,
                    "attachment_sha256": att_sha,
                    "status": "deferred",
                    "deduplicated": False,
                }

            digest = self.model_adapter.digest_inbox_item(
                {
                    "id": item_id,
                    "channel": channel,
                    "item_type": item_type,
                    "content": scrubbed,
                    "tags": norm_tags,
                    "sensitivity": norm_sens,
                    "attachment_sha256": att_sha,
                }
            )
            src_ref = f"inbox:{idempotency_key or item_id}"
            for mem in digest.memories:
                self.memory_add(
                    str(mem["content"]),
                    tags=list(mem.get("tags", norm_tags)),
                    sensitivity=str(mem.get("sensitivity", norm_sens)),
                    origin=norm_origin,
                    importance=int(mem.get("importance", 5)),
                    valid_until=mem.get("valid_until"),
                    source_ref=src_ref,
                )
            for rec in digest.records:
                self.record_add(
                    domain=str(rec["domain"]),
                    title=str(rec["title"]),
                    payload=dict(rec.get("payload", {})),
                    metrics=dict(rec.get("metrics", {})),
                    tags=list(rec.get("tags", norm_tags)),
                    sensitivity=str(rec.get("sensitivity", norm_sens)),
                    origin=norm_origin,
                    dedup_key=rec.get("dedup_key"),
                )
            for intent in digest.intents:
                self.intent_create(
                    title=str(intent["title"]),
                    content=str(intent["content"]),
                    trigger_type=str(intent.get("trigger_type", "event")),
                    trigger_at=intent.get("trigger_at"),
                    keywords=list(intent.get("keywords", [])),
                    tags=list(intent.get("tags", norm_tags)),
                    sensitivity=str(intent.get("sensitivity", norm_sens)),
                )

            digest_summary = {
                "summary": digest.summary,
                "memories": len(digest.memories),
                "records": len(digest.records),
                "intents": len(digest.intents),
            }
            conn.execute(
                "UPDATE inbox_items SET status = 'digested', digest_result_json = ?, processed_at = ? WHERE id = ?",
                (json.dumps(digest_summary, ensure_ascii=False), time.time(), item_id),
            )
            conn.commit()
            self._audit(
                "model_adapter",
                "model_digest",
                item_id,
                digest_summary,
                tokens_in=digest.usage.tokens_in,
                tokens_out=digest.usage.tokens_out,
                status="ok",
            )
            return {
                "id": item_id,
                "idempotency_key": idempotency_key,
                "scrubbed_content": scrubbed,
                "attachment_sha256": att_sha,
                "status": "digested",
                "digest": digest_summary,
                "deduplicated": False,
            }

    def consolidate(self, *, now: float | None = None) -> dict[str, Any]:
        with self._lock:
            conn = self._get_conn()
            now_ts = time.time() if now is None else float(now)

            # Archive expired ephemeral memories
            archived = conn.execute(
                "UPDATE memory_entries SET archived_at = ? WHERE valid_until IS NOT NULL AND valid_until < ? AND archived_at IS NULL",
                (now_ts, now_ts),
            ).rowcount
            conn.commit()

            # Structurally exclude untrusted and cron origins BEFORE building prompt
            rows = conn.execute(
                """
                SELECT id, content, tags_json, sensitivity, origin, importance, recall_count, created_at
                FROM memory_entries
                WHERE archived_at IS NULL AND origin NOT IN ('untrusted', 'cron')
                ORDER BY created_at DESC
                LIMIT 200
                """
            ).fetchall()
            candidates = [
                {
                    "id": str(r["id"]),
                    "content": str(r["content"]),
                    "tags": json.loads(r["tags_json"]),
                    "sensitivity": str(r["sensitivity"]),
                    "origin": str(r["origin"]),
                    "importance": int(r["importance"]),
                    "recall_count": int(r["recall_count"]),
                }
                for r in rows
            ]

            if self.model_adapter is None:
                self._append_dream_entry(
                    now_ts,
                    f"Pure-kernel sweep: archived {archived} expired entries; {len(candidates)} trusted candidates ready.",
                )
                return {
                    "mode": "pure_kernel",
                    "archived_expired": archived,
                    "applied_adds": 0,
                    "staged_edits": 0,
                }

            allowed, reason = self._check_model_budget(now_ts)
            if not allowed:
                self._audit(
                    "system",
                    "model_consolidate",
                    "DREAMS.md",
                    {"reason": reason},
                    status="circuit_open",
                )
                return {
                    "mode": "circuit_open",
                    "archived_expired": archived,
                    "applied_adds": 0,
                    "staged_edits": 0,
                }

            cur_memory = self._read_core_file("MEMORY.md")
            cur_profile = self._read_core_file("PROFILE.md")
            hashes = {
                "MEMORY.md": _sha256_text(cur_memory),
                "PROFILE.md": _sha256_text(cur_profile),
            }

            output = self.model_adapter.consolidate_memories(candidates, cur_memory, cur_profile)
            applied_adds = 0
            staged_edits = 0
            conflicts = 0

            for prop in output.proposals:
                try:
                    res = self.memory_propose_edit(
                        target=prop.target,
                        action=prop.action,
                        content=prop.content,
                        old_text=prop.old_text,
                        reason=prop.reason,
                        origin="agent",
                        unattended=True,
                        expected_hash=hashes.get(prop.target),
                    )
                    if res.get("applied"):
                        applied_adds += 1
                        hashes[prop.target] = str(res["new_hash"])
                    elif res.get("staged"):
                        staged_edits += 1
                except ConcurrencyConflictError:
                    conflicts += 1

            summary_text = output.dream_summary or (
                f"Applied {applied_adds} adds, staged {staged_edits} edits, archived {archived} expired."
            )
            self._append_dream_entry(now_ts, summary_text)
            self._audit(
                "model_adapter",
                "model_consolidate",
                "DREAMS.md",
                {
                    "applied_adds": applied_adds,
                    "staged_edits": staged_edits,
                    "conflicts": conflicts,
                    "archived_expired": archived,
                },
                tokens_in=output.usage.tokens_in,
                tokens_out=output.usage.tokens_out,
                status="ok",
            )
            return {
                "mode": "self_digest",
                "archived_expired": archived,
                "applied_adds": applied_adds,
                "staged_edits": staged_edits,
                "conflicts": conflicts,
                "dream_summary": summary_text,
            }

    def _append_dream_entry(self, ts: float, summary: str) -> None:
        dreams_path = self.home / "DREAMS.md"
        stamp = dt.datetime.fromtimestamp(ts, tz=dt.UTC).strftime("%Y-%m-%d %H:%M UTC")
        existing = (
            dreams_path.read_text(encoding="utf-8") if dreams_path.exists() else DEFAULT_DREAMS_MD
        )
        sep = "" if existing.endswith("\n") else "\n"
        _atomic_write_text(
            dreams_path, f"{existing}{sep}\n## {stamp}\n- {scrub_secrets(summary)}\n"
        )

    # --- Session Switch -----------------------------------------------------

    def session_configure(
        self,
        session_id: str,
        *,
        mode: str | None = None,
        max_sensitivity: str | None = None,
        paused: bool | None = None,
        active_project: str | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            conn = self._get_conn()
            cur = self._get_session_state(session_id) or {
                "session_id": session_id,
                "mode": "full",
                "max_sensitivity": "confidential",
                "paused": False,
                "active_project": None,
            }
            new_mode = cur["mode"] if mode is None else mode.strip().lower()
            if new_mode not in {"off", "cli", "full"}:
                raise ValueError(f"Invalid session mode '{new_mode}'. Expected off, cli, or full.")
            new_sens = (
                cur["max_sensitivity"]
                if max_sensitivity is None
                else normalize_sensitivity(max_sensitivity)
            )
            new_paused = cur["paused"] if paused is None else bool(paused)
            new_proj = cur["active_project"] if active_project is None else active_project
            now = time.time()

            conn.execute(
                """
                INSERT INTO session_states (session_id, mode, max_sensitivity, paused, active_project, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(session_id) DO UPDATE SET
                    mode = excluded.mode,
                    max_sensitivity = excluded.max_sensitivity,
                    paused = excluded.paused,
                    active_project = excluded.active_project,
                    updated_at = excluded.updated_at
                """,
                (session_id, new_mode, new_sens, int(new_paused), new_proj, now),
            )
            conn.commit()
            return {
                "session_id": session_id,
                "mode": new_mode,
                "max_sensitivity": new_sens,
                "paused": new_paused,
                "active_project": new_proj,
            }

    # --- Consistent Hot Backup (VACUUM INTO) --------------------------------

    def backup(self, out_dir: str | Path) -> dict[str, Any]:
        dest = Path(out_dir)
        dest.mkdir(parents=True, exist_ok=True)
        dest_db = dest / "brain.sqlite"
        if dest_db.exists():
            dest_db.unlink()

        with self._lock:
            conn = self._get_conn()
            conn.execute("VACUUM INTO ?", (str(dest_db),))

            for fname in ("PROFILE.md", "MEMORY.md", "RULES.md", "DREAMS.md"):
                src = self.home / fname
                if src.is_file():
                    shutil.copy2(src, dest / fname)

            for dname in ("daily", "attachments", "plugins"):
                src_d = self.home / dname
                if src_d.is_dir():
                    shutil.copytree(src_d, dest / dname, dirs_exist_ok=True)

        # Verify backup DB integrity outside write lock
        check_conn = sqlite3.connect(str(dest_db))
        try:
            integrity = str(check_conn.execute("PRAGMA integrity_check;").fetchone()[0])
        finally:
            check_conn.close()

        ok = integrity.lower() == "ok"
        self._audit(
            "owner", "backup", str(dest), {"integrity": integrity}, status="ok" if ok else "failed"
        )
        return {
            "backup_dir": str(dest),
            "db_path": str(dest_db),
            "integrity": integrity,
            "integrity_ok": ok,
        }

    def get_audit_logs(self, *, limit: int = 50) -> list[dict[str, Any]]:
        with self._lock:
            conn = self._get_conn()
            rows = conn.execute(
                "SELECT * FROM audit_logs ORDER BY ts DESC LIMIT ?", (int(limit),)
            ).fetchall()
            return [
                {
                    "id": str(r["id"]),
                    "ts": float(r["ts"]),
                    "actor": str(r["actor"]),
                    "action": str(r["action"]),
                    "target": r["target"],
                    "details": json.loads(r["details_json"]),
                    "tokens_in": int(r["tokens_in"]),
                    "tokens_out": int(r["tokens_out"]),
                    "status": str(r["status"]),
                }
                for r in rows
            ]

    def list_memories(
        self,
        *,
        query: str = "",
        tag: str = "",
        sensitivity: str = "",
        origin: str = "",
        include_expired: bool = False,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        with self._lock:
            if query.strip():
                tags_filter = [tag.strip()] if tag.strip() else None
                hits = self.memory_search(
                    query.strip(),
                    tags=tags_filter,
                    max_sensitivity="confidential",
                    include_expired=include_expired,
                    limit=limit,
                )
                if sensitivity.strip():
                    hits = [h for h in hits if h["sensitivity"] == sensitivity.strip().lower()]
                if origin.strip():
                    hits = [h for h in hits if h["origin"] == origin.strip().lower()]
                return hits

            conn = self._get_conn()
            now_ts = time.time()
            rows = conn.execute(
                "SELECT * FROM memory_entries WHERE archived_at IS NULL ORDER BY created_at DESC LIMIT ?",
                (max(limit * 2, 200),),
            ).fetchall()
            out: list[dict[str, Any]] = []
            for row in rows:
                valid_until = row["valid_until"]
                expired = valid_until is not None and float(valid_until) < now_ts
                if not include_expired and expired:
                    continue
                if sensitivity.strip() and str(row["sensitivity"]) != sensitivity.strip().lower():
                    continue
                if origin.strip() and str(row["origin"]) != origin.strip().lower():
                    continue
                row_tags: list[str] = json.loads(row["tags_json"])
                if tag.strip() and tag.strip().lower() not in {t.lower() for t in row_tags}:
                    continue
                out.append(
                    {
                        "id": str(row["id"]),
                        "content": str(row["content"]),
                        "tags": row_tags,
                        "sensitivity": str(row["sensitivity"]),
                        "origin": str(row["origin"]),
                        "source_ref": row["source_ref"],
                        "project_key": row["project_key"],
                        "importance": int(row["importance"]),
                        "recall_count": int(row["recall_count"]),
                        "valid_until": valid_until,
                        "expired": expired,
                        "created_at": float(row["created_at"]),
                    }
                )
                if len(out) >= limit:
                    break
            return out

    def get_dashboard_overview(self) -> dict[str, Any]:
        with self._lock:
            conn = self._get_conn()
            now_ts = time.time()

            core_specs = [
                ("MEMORY.md", self.memory_char_limit),
                ("PROFILE.md", self.profile_char_limit),
                ("RULES.md", self.rules_char_limit),
                ("DREAMS.md", None),
            ]
            core_files: list[dict[str, Any]] = []
            for fname, cap in core_specs:
                content = self._read_core_file(fname)
                core_files.append(
                    {
                        "name": fname,
                        "content": content,
                        "length": len(content),
                        "limit": cap,
                        "hash": _sha256_text(content),
                    }
                )

            memories = self.list_memories(include_expired=True, limit=150)
            tag_counts: dict[str, int] = {}
            expired_count = 0
            for m in memories:
                if m.get("expired"):
                    expired_count += 1
                for t in m["tags"]:
                    tag_counts[t] = tag_counts.get(t, 0) + 1

            intent_rows = conn.execute(
                "SELECT * FROM standing_intents ORDER BY created_at DESC LIMIT 100"
            ).fetchall()
            intents = [
                {
                    "id": str(r["id"]),
                    "title": str(r["title"]),
                    "content": str(r["content"]),
                    "trigger_type": str(r["trigger_type"]),
                    "trigger_at": r["trigger_at"],
                    "keywords": json.loads(r["keywords_json"]),
                    "tags": json.loads(r["tags_json"]),
                    "sensitivity": str(r["sensitivity"]),
                    "status": str(r["status"]),
                    "cooldown_seconds": int(r["cooldown_seconds"]),
                    "max_fires": int(r["max_fires"]),
                    "fire_count": int(r["fire_count"]),
                    "expires_at": r["expires_at"],
                }
                for r in intent_rows
            ]

            all_records = self.record_query(max_sensitivity="confidential")["records"]
            domains = sorted({str(r["domain"]) for r in all_records})
            pack_aggregations: dict[str, Any] = {}
            for dom in domains:
                pack_aggregations[dom] = self.record_query(
                    domain=dom, max_sensitivity="confidential", aggregate=True
                )["aggregation"]

            inbox_rows = conn.execute(
                "SELECT * FROM inbox_items ORDER BY created_at DESC LIMIT 30"
            ).fetchall()
            inbox_items = [
                {
                    "id": str(r["id"]),
                    "channel": str(r["channel"]),
                    "item_type": str(r["item_type"]),
                    "content": str(r["scrubbed_content"]),
                    "tags": json.loads(r["tags_json"]),
                    "sensitivity": str(r["sensitivity"]),
                    "status": str(r["status"]),
                    "attachment_sha256": r["attachment_sha256"],
                    "created_at": float(r["created_at"]),
                }
                for r in inbox_rows
            ]

            sess_rows = conn.execute(
                "SELECT * FROM session_states ORDER BY updated_at DESC LIMIT 50"
            ).fetchall()
            sessions = [
                {
                    "session_id": str(r["session_id"]),
                    "mode": str(r["mode"]),
                    "max_sensitivity": str(r["max_sensitivity"]),
                    "paused": bool(r["paused"]),
                    "active_project": r["active_project"],
                    "updated_at": float(r["updated_at"]),
                }
                for r in sess_rows
            ]

            pending = self.list_pending(status="pending")
            audit_logs = self.get_audit_logs(limit=40)
            att_count = int(conn.execute("SELECT COUNT(*) FROM attachments_meta").fetchone()[0])
            agent_policies = self.agent_policy_list()
            plugins = self.list_plugins(include_disabled=True, include_schema=True)

            return {
                "home": str(self.home),
                "generated_at": now_ts,
                "model_mode": "self_digest" if self.model_adapter is not None else "pure_kernel",
                "stats": {
                    "total_memories": len(memories),
                    "active_memories": len(memories) - expired_count,
                    "expired_memories": expired_count,
                    "total_records": len(all_records),
                    "armed_intents": sum(
                        1 for i in intents if i["status"] in {"pending", "armed", "fired"}
                    ),
                    "pending_edits": len(pending),
                    "inbox_total": len(inbox_items),
                    "attachments": att_count,
                    "agents_count": len(agent_policies),
                    "plugins_enabled": sum(1 for p in plugins if p["enabled"]),
                    "plugins_total": len(plugins),
                },
                "core_files": core_files,
                "tags": dict(sorted(tag_counts.items(), key=lambda kv: (-kv[1], kv[0]))),
                "memories": memories,
                "intents": intents,
                "records": all_records,
                "pack_aggregations": pack_aggregations,
                "plugins": plugins,
                "pending": pending,
                "inbox": inbox_items,
                "sessions": sessions,
                "agent_policies": agent_policies,
                "audit_logs": audit_logs,
            }
