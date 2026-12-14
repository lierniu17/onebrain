"""Optional pluggable ModelAdapter interface (AFK 1 stub)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass(frozen=True)
class ModelUsage:
    tokens_in: int = 0
    tokens_out: int = 0


@dataclass(frozen=True)
class DigestOutput:
    memories: list[dict[str, Any]] = field(default_factory=list)
    records: list[dict[str, Any]] = field(default_factory=list)
    intents: list[dict[str, Any]] = field(default_factory=list)
    summary: str = ""
    usage: ModelUsage = field(default_factory=ModelUsage)


@dataclass(frozen=True)
class ConsolidationProposal:
    action: str  # "add" | "patch" | "remove"
    target: str  # "MEMORY.md" | "PROFILE.md"
    content: str | None = None
    old_text: str | None = None
    reason: str = ""
    source_entry_ids: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class ConsolidationOutput:
    proposals: list[ConsolidationProposal] = field(default_factory=list)
    dream_summary: str = ""
    usage: ModelUsage = field(default_factory=ModelUsage)


class ModelAdapter(Protocol):
    def digest_inbox_item(self, item: dict[str, Any]) -> DigestOutput: ...

    def consolidate_memories(
        self,
        candidates: list[dict[str, Any]],
        current_memory_md: str,
        current_profile_md: str,
    ) -> ConsolidationOutput: ...
