# OneBrain (`onebrain`)

**OneBrain** is a self-hosted, local-first / single-cloud-primary universal personal memory and multi-scenario brain hub for every AI agent you use (**DSH, Claude Code, Codex, Cursor, Kimi, OpenClaw, CoPaw, WorkBuddy**).

It unifies work and life in one human-readable **Markdown + SQLite WAL** store with soft tags, 3-tier sensitivity filtering, session switches, zero-LLM standing intents, pluggable Scenario Packs, dual-protocol MCP (`stdio` + `Streamable HTTP`), and a Universal Mobile Inbox (`POST /inbox`).

---

## Core Highlights

- **Unified Brain, Not Silos**: Work and life live in one brain with multi-value `tags` (so checking "am I free Friday night?" sees both your work release meeting and your dietary note), protected by `normal` / `private` / `confidential` sensitivity gates and per-session `off` / `cli` / `full` switches.
- **No Hidden Black Boxes**: Curated state lives in `PROFILE.md`, `MEMORY.md`, `RULES.md`, `daily/YYYY-MM-DD.md`, and `DREAMS.md` (browseable in Obsidian), paired with SQLite WAL + FTS5 (CJK & English) + external SHA-256 `attachments/`.
- **Production Safety Guardrails**:
  - Unforgeable provenance (`owner` / `agent` / `untrusted` / `cron`) blocks web/cron memory poisoning and demotes cron noise in FTS5 search.
  - Frozen startup snapshots with hard char budgets preserve LLM prefix caching.
  - Unattended nightly consolidation allows `add` only; `patch` / `remove` stage into `pending_edits` for human approval, with optimistic-lock hash checks and `preimages` snapshots.
  - Temporal `valid_until` expiry, cascading `forget`, `VACUUM INTO` hot backups, secret redaction, and model budget circuit breakers + `audit_logs`.
- **Dual-Mode Architecture**:
  - **Pure Kernel Mode (0 API keys)**: 100% deterministic memory, search, intents, packs, and MCP driven by your host Agent.
  - **Self-Digest Mode (optional OpenAI-compatible `ModelAdapter`)**: Set `ONEBRAIN_MODEL_BASE_URL`, `ONEBRAIN_MODEL_API_KEY`, and `ONEBRAIN_MODEL_NAME` to independently digest `/inbox` items and run nightly consolidation.

---

## Quick Start

```bash
# Install with uv (Python 3.11+ with SQLite FTS5)
uv sync --python 3.12

# 1. Initialize workspace (idempotent — never overwrites existing Markdown/SQLite data)
uv run onebrain init --home ~/.onebrain

# 2. Run local stdio MCP server (for Claude Code, Codex, Cursor, DSH)
uv run onebrain mcp --home ~/.onebrain

# 3. Run Streamable HTTP Remote MCP + Universal Inbox server
export ONEBRAIN_AUTH_TOKEN="replace-with-strong-random-token"
uv run onebrain serve --home ~/.onebrain --host 127.0.0.1 --port 8765
```

> Both `onebrain` and alias `upb` are registered as CLI commands.

---

## CLI Reference

| Command | Description |
| :--- | :--- |
| `onebrain init [--home DIR]` | Idempotently initialize Markdown files, `attachments/`, and SQLite WAL DB |
| `onebrain mcp [--home DIR]` | Start local `stdio` JSON-RPC 2.0 MCP Server |
| `onebrain serve [--host H] [--port P] [--token T]` | Start Visual Memory Dashboard (`/`), Streamable HTTP Remote MCP (`/mcp`), Universal Inbox (`/inbox`), and `/health` |
| `onebrain bootstrap [--session-id ID] [--max-sensitivity LVL]` | Output frozen bootstrap snapshot for host hooks |
| `onebrain connect <antigravity\|agy\|dsh\|claude\|codex\|cursor\|kimi\|generic> [--target-dir DIR] [--remote-url URL]` | Generate/merge idempotent connector config & `SKILL.md` for any MCP/Skill host |
| `onebrain session <id> --mode <off\|cli\|full> [--max-sensitivity LVL]` | Configure per-session mode and privacy cap |
| `onebrain pause <id>` / `onebrain resume <id>` | Mute or resume recording & intent firing mid-session |
| `onebrain consolidate` | Run nightly consolidation sweep (stages `patch`/`remove` to `pending_edits`) |
| `onebrain pending list \| approve <id> \| reject <id>` | Review and resolve staged memory edits and external actions |
| `onebrain forget [--entry-id ID \| --source-ref REF]` | Cascading purge across SQLite, FTS5, Markdown, inbox, and unreferenced attachments |
| `onebrain pack list` | Legacy alias for listing active plugins |
| `onebrain plugin list \| enable \| disable \| pin \| unpin \| trust \| create \| remove` | Manage built-in & user zero-code `plugin.yaml` / trusted `plugin.py` plugins |
| `onebrain backup --out DIR` | Create consistent SQLite `VACUUM INTO` hot backup + Markdown copy + integrity check |
| `onebrain memory add <text>` / `onebrain search <query>` | Quick CLI-mode memory capture & FTS5 search |
| `onebrain record add --domain D --title T` / `onebrain bill add --amount-cents N --title T` | Quick CLI-mode structured record / integer-cent bill entry |

---

## Connecting AI Agents (`onebrain connect`)

- **Antigravity (`agy`)**: `onebrain connect antigravity --home ~/.onebrain --target-dir ~/.gemini/config` (merges `mcp_config.json` + installs `skills/onebrain/SKILL.md` for progressive disclosure)
- **Claude Code**: `onebrain connect claude --target-dir .` (merges `.claude/settings.json` + `CLAUDE.md`)
- **Codex CLI**: `onebrain connect codex --target-dir .` (merges `config.toml` + `AGENTS.md`)
- **Cursor**: `onebrain connect cursor --target-dir .` (merges `.cursor/mcp.json` + `.cursor/rules/onebrain.mdc`)
- **DSH (DeepSeek Harness)**: `onebrain connect dsh --target-dir .` (merges `cordis.patch.yml` — *version assumption: `deepseek-harness >= 0.3.0`, experimental host plugin schema*)
- **Kimi App / Kimi Work**: `onebrain connect kimi --remote-url https://your-host/mcp --target-dir .` (generates `mcp.json` + open `SKILL.md` from [skills/onebrain/SKILL.md](skills/onebrain/SKILL.md))
- **Any Other MCP/Skill Client** *(OpenClaw, CoPaw, WorkBuddy, Windsurf, Cline, Zed, Cherry Studio, etc.)*: `onebrain connect generic --target-dir ./onebrain-bundle` (outputs standard `mcp.json` + `skills/onebrain/SKILL.md` + `AGENTS.md`)

---

## Cloud Self-Hosting (Docker + Tailscale)

```bash
export ONEBRAIN_AUTH_TOKEN="your-strong-random-token"
docker compose up -d
```

- `onebrain serve` refuses to bind non-loopback addresses (`0.0.0.0`) unless a non-empty auth token is configured.
- Pair with **Tailscale** so your Mac agents connect privately to your cloud Remote MCP while mobile shortcuts post to `POST /inbox` (see [docs/mobile-shortcuts.md](docs/mobile-shortcuts.md)).

---

## Development & Verification

```bash
uv run pytest
uv run ruff check src tests
uv run mypy src
```
