# OneBrain (`onebrain`) v0.1 — Specification & Contracts (`SPEC.md`)

> **OneBrain** is a self-hosted, local-first / single-cloud-primary universal personal memory and multi-scenario brain hub.
> It unifies work and life memory in one human-readable Markdown + SQLite WAL store, exposes dual-protocol MCP (`stdio` + `Streamable HTTP`), a Universal Inbox API (`POST /inbox`), an open `SKILL.md` pack, optional lightweight `ModelAdapter` self-digestion, and multi-agent connector templates (**DSH / Claude Code / Codex / Cursor / Kimi**).

---

## 1. Storage Layout & SQLite Schema (Contract 1)

Default home directory: `ONEBRAIN_HOME` env var or `./.onebrain` (overridable via `--home`).

### 1.1 Human-Readable Markdown Layer
- `PROFILE.md` — Core operator profile & stable preferences (default hard cap: `2500` chars).
- `MEMORY.md` — Curated durable semantic memory (default hard cap: `2200` chars).
- `RULES.md` — Explicit operator rules and behavioral boundaries (default hard cap: `2500` chars).
- `daily/YYYY-MM-DD.md` — Append-friendly daily episodic logs.
- `DREAMS.md` — Append-only human-readable audit log of consolidation sweeps (never used as a promotion source).

### 1.2 SQLite WAL Database (`brain.sqlite`)
Every connection MUST enforce:
- `PRAGMA journal_mode = WAL;`
- `PRAGMA busy_timeout = 5000;`
- `PRAGMA foreign_keys = ON;`
- In-process write serialization lock so concurrent threads/requests never raise `SQLITE_BUSY`.

Required tables:
1. `memory_entries`:
   - `id TEXT PRIMARY KEY`, `content TEXT NOT NULL`, `tags_json TEXT NOT NULL`, `sensitivity TEXT NOT NULL CHECK(sensitivity IN ('normal','private','confidential'))`, `origin TEXT NOT NULL CHECK(origin IN ('owner','agent','untrusted','cron'))`, `source_ref TEXT`, `project_key TEXT`, `importance INTEGER NOT NULL DEFAULT 5`, `valid_until REAL`, `recall_count INTEGER NOT NULL DEFAULT 0`, `created_at REAL NOT NULL`, `updated_at REAL NOT NULL`, `archived_at REAL`.
2. `fts_index`:
   - `CREATE VIRTUAL TABLE fts_index USING fts5(entry_id UNINDEXED, content, tags_text, tokenize='trigram');`
   - Supports CJK & English full-text search (with hybrid exact/substring fallback for 1–2 char CJK queries where trigram tokens do not apply).
3. `standing_intents`:
   - `id TEXT PRIMARY KEY`, `title TEXT NOT NULL`, `content TEXT NOT NULL`, `trigger_type TEXT NOT NULL CHECK(trigger_type IN ('time','event','hybrid'))`, `trigger_at REAL`, `keywords_json TEXT NOT NULL`, `tags_json TEXT NOT NULL`, `sensitivity TEXT NOT NULL`, `status TEXT NOT NULL CHECK(status IN ('pending','armed','fired','done','cancelled','expired'))`, `cooldown_seconds INTEGER NOT NULL DEFAULT 86400`, `max_fires INTEGER NOT NULL DEFAULT 3`, `fire_count INTEGER NOT NULL DEFAULT 0`, `last_fired_at REAL`, `expires_at REAL`, `created_at REAL NOT NULL`, `updated_at REAL NOT NULL`.
4. `records` (universal structured records table):
   - `id TEXT PRIMARY KEY`, `domain TEXT NOT NULL`, `ts REAL NOT NULL`, `title TEXT NOT NULL`, `tags_json TEXT NOT NULL`, `sensitivity TEXT NOT NULL`, `origin TEXT NOT NULL`, `dedup_key TEXT`, `metrics_json TEXT NOT NULL`, `payload_json TEXT NOT NULL`, `created_at REAL NOT NULL`, `updated_at REAL NOT NULL`.
5. `inbox_items`:
   - `id TEXT PRIMARY KEY`, `idempotency_key TEXT UNIQUE`, `channel TEXT NOT NULL`, `item_type TEXT NOT NULL`, `raw_content TEXT NOT NULL`, `scrubbed_content TEXT NOT NULL`, `tags_json TEXT NOT NULL`, `sensitivity TEXT NOT NULL`, `origin TEXT NOT NULL`, `attachment_sha256 TEXT`, `status TEXT NOT NULL CHECK(status IN ('pending','digested','deferred','failed'))`, `digest_result_json TEXT`, `created_at REAL NOT NULL`, `processed_at REAL`.
6. `pending_edits`:
   - `id TEXT PRIMARY KEY`, `kind TEXT NOT NULL CHECK(kind IN ('memory_edit','action'))`, `target TEXT NOT NULL`, `action TEXT NOT NULL`, `old_text TEXT`, `new_content TEXT`, `reason TEXT`, `origin TEXT NOT NULL`, `payload_json TEXT NOT NULL`, `status TEXT NOT NULL CHECK(status IN ('pending','approved','rejected'))`, `created_at REAL NOT NULL`, `resolved_at REAL`.
7. `preimages`:
   - `id TEXT PRIMARY KEY`, `target_file TEXT NOT NULL`, `content_hash TEXT NOT NULL`, `content TEXT NOT NULL`, `reason TEXT`, `created_at REAL NOT NULL`.
8. `session_states`:
   - `session_id TEXT PRIMARY KEY`, `mode TEXT NOT NULL CHECK(mode IN ('off','cli','full'))`, `max_sensitivity TEXT NOT NULL CHECK(max_sensitivity IN ('normal','private','confidential'))`, `paused INTEGER NOT NULL DEFAULT 0`, `active_project TEXT`, `updated_at REAL NOT NULL`.
9. `audit_logs`:
   - `id TEXT PRIMARY KEY`, `ts REAL NOT NULL`, `actor TEXT NOT NULL`, `action TEXT NOT NULL`, `target TEXT`, `details_json TEXT NOT NULL`, `tokens_in INTEGER NOT NULL DEFAULT 0`, `tokens_out INTEGER NOT NULL DEFAULT 0`, `status TEXT NOT NULL`.
10. `attachments_meta` (tracking external files):
    - `sha256 TEXT PRIMARY KEY`, `rel_path TEXT NOT NULL`, `mime_type TEXT NOT NULL`, `size_bytes INTEGER NOT NULL`, `created_at REAL NOT NULL`.

### 1.3 Content-Addressed External Attachments
- Binary payloads (screenshots, PDFs, audio, receipts) MUST be stored at `attachments/YYYY/MM/<sha256>` (deduplicated by SHA-256).
- Large binary blobs MUST NEVER be stored inside SQLite columns.

---

## 2. Unified Brain, Soft Tags, Sensitivity & Frozen Snapshot (Contract 2)

- Work and life coexist in one unified brain; items carry multi-value `tags` (e.g., `["work", "life", "client-a"]`) and optional `project_key`.
- Sensitivity hierarchy: `normal (0) < private (1) < confidential (2)`.
  - Lines/sections in core Markdown files may carry `<!-- sensitivity: private -->` or `<!-- sensitivity: confidential -->` annotations; unmarked entries default to `normal`.
  - When a caller specifies `max_sensitivity="normal"`, `private` and `confidential` items MUST NOT appear in `get_bootstrap_context` or `memory_search` or `record_query` results.
- `get_bootstrap_context` returns a deterministic **frozen snapshot** (preserving LLM prefix cache) and enforces hard char caps on `PROFILE.md` (`2500`) and `MEMORY.md` (`2200`). Exceeding a cap raises `BudgetExceededError` rather than silently truncating.

---

## 3. FTS5 CJK Search, Temporal Expiry & Cron Demotion (Contract 3)

- `memory_search` supports CJK and English queries, filtering by `tags`, `max_sensitivity`, `after_ts`, `before_ts`, and `include_expired` (default `False`).
- Entries with `valid_until < now` are excluded from default search and marked expired/archived during sweeps.
- Entries with `origin='cron'` receive a structural ranking demotion factor (e.g., `0.25x`) so repetitive cron output never drowns out `owner` memories ("recall blindness").
- Active `project_key` boosts matching project memories without hiding global personal memories.

---

## 4. Provenance, Approval Gates, Optimistic Lock & Cascading Forget (Contract 4)

- `origin` is stored in a dedicated SQLite column and NEVER parsed from prose text.
- `untrusted` and `cron` origins are structurally barred from automatic promotion into `PROFILE.md` / `MEMORY.md`.
- Unattended consolidation (`consolidate`) permits `add` (subject to budget and optimistic lock) and MUST stage any `patch` or `remove` into `pending_edits` (`status='pending'`) for explicit human approval (`pending approve` / `pending reject`).
- Before writing `PROFILE.md` / `MEMORY.md` / `RULES.md`:
  1. Verify `expected_hash` matches current on-disk SHA-256 (optimistic concurrency lock); on mismatch, abort overwrite and raise/record `ConcurrencyConflictError` without clobbering user edits.
  2. Persist the full pre-write content into `preimages`.
  3. Write atomically via temp file + `os.replace`.
- High-risk / external actions (e.g., `send_email`, `delete_data`) invoked via `action_propose` MUST be staged in `pending_edits(kind='action')` rather than executed immediately.
- `memory_forget(entry_id=..., source_ref=...)` cascades across `memory_entries`, `fts_index`, Markdown files (removing matching lines/blocks), `inbox_items`, and garbage-collects any unreferenced files in `attachments/` + `attachments_meta`.

---

## 5. Standing Intents State Machine (Contract 5)

- Lifecycle: `pending -> armed -> fired -> done | cancelled | expired`.
- Zero-LLM rule matching (`intent_match(message, now, max_sensitivity)`):
  - Matches `time`/`hybrid` intents when `trigger_at <= now`.
  - Matches `event`/`hybrid` intents via CJK substring or English whole-word match on `keywords`.
  - Enforces `expires_at` (auto-transitions to `expired`), `cooldown_seconds` (default `86400`), and `max_fires` (default `3`; marks `done` or stops firing once `fire_count >= max_fires`).

---

## 6. Pluggable Scenario Packs (Contract 6)

- Packs register under `onebrain.packs` by declaring: `name`, `domain`, `description`, `validate(payload, metrics)`, `aggregate(rows)`, and `skill_snippet`.
- Built-in reference packs (v0.1):
  1. **`meeting` (Work Pack)**: Validates meeting decisions, attendees, and open action items; aggregates open follow-ups by owner/status.
  2. **`bill` (Life Pack)**: Enforces integer-cent amounts (`amount_cents: int`, zero float arithmetic), `tx_type` in `('expense', 'refund', 'income', 'internal_transfer')`, cross-channel deduplication via `dedup_key` or `(ts_bucket, amount_cents, channel_link)`, refund offset against original expense, and excludes `internal_transfer` from net expense aggregation.
- Arbitrary custom domains can write directly to `records` without schema migration.

---

## 7. Dual-Mode `ModelAdapter`, Circuit Breaker & Audit Logs (Contract 7)

- **Pure Kernel Mode (no API keys)**: All core storage, MCP tools, `/inbox` staging, FTS5 search, intents, packs, and backups work 100% with zero LLM calls or API keys.
- **Self-Digest Mode (`ModelAdapter`)**: Optional pluggable OpenAI-compatible adapter interface (`digest_inbox_item`, `consolidate_memories`).
- **Circuit Breaker & Anti-Loop**:
  - Configurable `max_calls_per_hour`, `max_calls_per_day`, `max_tokens_per_day`.
  - Rejects self-loop items tagged with `X-OneBrain-Loop-Guard` / `origin='onebrain-self'`.
  - On budget exceeded, degrades gracefully: keeps inbox items `deferred`, skips LLM calls, and writes an `audit_logs` row with `status='circuit_open'`.

---

## 8. Consistent Hot Backup & Restore (Contract 8)

- `onebrain backup --out <dir>` MUST execute `VACUUM INTO ?` against `brain.sqlite` (safe under live WAL writes), copy Markdown files + `attachments/`, and run `PRAGMA integrity_check` on the backup DB.
- Restoring the backup directory into a fresh `ONEBRAIN_HOME` reproduces all memories, records, intents, and FTS5 searchability identically.

---

## 9. Dual-Protocol MCP, `/inbox` & `SKILL.md` (Contract 9)

- **MCP Tools** (identical over `stdio` and `Streamable HTTP`):
  - `get_bootstrap_context`, `memory_add`, `memory_search`, `memory_propose_edit`, `memory_forget`, `intent_create`, `intent_match`, `intent_update_status`, `record_add`, `record_query`, `action_propose`, `session_configure`.
- **Streamable HTTP Server (`onebrain serve`)**:
  - Refuses non-loopback bind (`host not in {'127.0.0.1', 'localhost', '::1'}`) unless a non-empty auth token is configured.
  - `POST /mcp` and `POST /inbox` require `Authorization: Bearer <token>` (missing/wrong token -> HTTP `401`).
  - `POST /inbox` supports JSON and multipart file upload, idempotency via `idempotency_key` (duplicate returns existing item without re-inserting), and mandatory secret redaction (API keys, Bearer tokens, AWS/OpenAI/DeepSeek/GitHub token patterns) before storage.
- **Open `SKILL.md`**: Placed in repository root/templates (`skills/onebrain/SKILL.md`), compatible with Kimi App / DSH / Claude Code / Codex skill conventions.

---

## 10. Session Switch, Multi-Agent Connectors & Docker Self-Hosting (Contract 10)

- Session modes: `off` (blocks bootstrap & writes, zero overhead), `cli` (on-demand CLI access), `full` (full bootstrap + MCP + hooks), plus mid-session `pause` / `resume` persisted in `session_states`.
- CLI (`onebrain` / alias `upb`):
  - `init`, `mcp`, `serve`, `consolidate`, `connect <dsh|claude|codex|cursor|kimi>`, `pause`, `resume`, `session`, `pending <list|approve|reject>`, `forget`, `pack list`, `backup`, `memory add`, `search`, `record add`, `bill add`.
- `init` and `connect` MUST be idempotent and non-destructive (never overwrite user-edited Markdown or existing SQLite data).
- Ships `docker-compose.yml` + `Dockerfile` + mobile shortcut examples (`docs/mobile-shortcuts.md`) + verified `README.md`.
