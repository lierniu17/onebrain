"""Core OneBrain engine public interface stub (AFK 1 red state)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from onebrain.adapters import ModelAdapter


class OneBrainError(Exception):
    """Base error for OneBrain."""


class BudgetExceededError(OneBrainError):
    """Raised when a curated core Markdown file exceeds its character budget."""


class ConcurrencyConflictError(OneBrainError):
    """Raised when optimistic lock hash check fails on a Markdown write."""


class SecurityPolicyError(OneBrainError):
    """Raised when an operation violates provenance, sensitivity, or network bind policy."""


class OneBrain:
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
    ) -> None:
        self.home = Path(home)
        self.model_adapter = model_adapter
        self.profile_char_limit = profile_char_limit
        self.memory_char_limit = memory_char_limit
        self.rules_char_limit = rules_char_limit
        self.max_calls_per_hour = max_calls_per_hour
        self.max_calls_per_day = max_calls_per_day
        self.max_tokens_per_day = max_tokens_per_day

    def init_workspace(self) -> dict[str, Any]:
        raise NotImplementedError

    def close(self) -> None:
        pass

    def get_bootstrap_context(
        self,
        *,
        session_id: str | None = None,
        max_sensitivity: str = "confidential",
        active_project: str | None = None,
    ) -> dict[str, Any]:
        raise NotImplementedError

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
    ) -> dict[str, Any]:
        raise NotImplementedError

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
    ) -> list[dict[str, Any]]:
        raise NotImplementedError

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
    ) -> dict[str, Any]:
        raise NotImplementedError

    def memory_forget(
        self,
        *,
        entry_id: str | None = None,
        source_ref: str | None = None,
    ) -> dict[str, Any]:
        raise NotImplementedError

    def store_attachment(self, data: bytes, *, mime_type: str = "application/octet-stream") -> dict[str, Any]:
        raise NotImplementedError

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
    ) -> dict[str, Any]:
        raise NotImplementedError

    def intent_match(
        self,
        message: str,
        *,
        now: float | None = None,
        max_sensitivity: str = "confidential",
        session_id: str | None = None,
    ) -> list[dict[str, Any]]:
        raise NotImplementedError

    def intent_update_status(self, intent_id: str, status: str) -> dict[str, Any]:
        raise NotImplementedError

    def record_add(
        self,
        *,
        domain: str,
        title: str,
        payload: dict[str, Any] | None = None,
        metrics: dict[str, Any] | None = None,
        tags: list[str] | None = None,
        sensitivity: str = "normal",
        origin: str = "owner",
        ts: float | None = None,
        dedup_key: str | None = None,
        session_id: str | None = None,
    ) -> dict[str, Any]:
        raise NotImplementedError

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
    ) -> dict[str, Any]:
        raise NotImplementedError

    def list_packs(self) -> list[dict[str, Any]]:
        raise NotImplementedError

    def action_propose(
        self,
        *,
        action_type: str,
        payload: dict[str, Any],
        reason: str = "",
        origin: str = "agent",
    ) -> dict[str, Any]:
        raise NotImplementedError

    def list_pending(self, *, status: str = "pending") -> list[dict[str, Any]]:
        raise NotImplementedError

    def resolve_pending(self, pending_id: str, *, approve: bool) -> dict[str, Any]:
        raise NotImplementedError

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
        raise NotImplementedError

    def consolidate(self, *, now: float | None = None) -> dict[str, Any]:
        raise NotImplementedError

    def session_configure(
        self,
        session_id: str,
        *,
        mode: str | None = None,
        max_sensitivity: str | None = None,
        paused: bool | None = None,
        active_project: str | None = None,
    ) -> dict[str, Any]:
        raise NotImplementedError

    def backup(self, out_dir: str | Path) -> dict[str, Any]:
        raise NotImplementedError

    def get_audit_logs(self, *, limit: int = 50) -> list[dict[str, Any]]:
        raise NotImplementedError
