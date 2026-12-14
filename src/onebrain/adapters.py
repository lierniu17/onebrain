"""Optional pluggable ModelAdapter interface and OpenAI-compatible implementation."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx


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


class OpenAICompatibleAdapter:
    """Thin OpenAI-compatible adapter (works with DeepSeek, Kimi, Doubao, OpenAI, Ollama)."""

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        model: str,
        timeout: float = 30.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.timeout = timeout

    @classmethod
    def from_env(cls) -> OpenAICompatibleAdapter | None:
        api_key = os.environ.get("ONEBRAIN_MODEL_API_KEY", "").strip()
        base_url = os.environ.get("ONEBRAIN_MODEL_BASE_URL", "").strip()
        model = os.environ.get("ONEBRAIN_MODEL_NAME", "").strip()
        if not (api_key and base_url and model):
            return None
        return cls(base_url=base_url, api_key=api_key, model=model)

    def _chat_json(self, system: str, user: str) -> tuple[dict[str, Any], ModelUsage]:
        url = f"{self.base_url}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": self.model,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": 0.1,
        }
        resp = httpx.post(url, headers=headers, json=payload, timeout=self.timeout)
        resp.raise_for_status()
        data = resp.json()
        raw_content = data["choices"][0]["message"]["content"]
        usage_raw = data.get("usage") or {}
        usage = ModelUsage(
            tokens_in=int(usage_raw.get("prompt_tokens", 0)),
            tokens_out=int(usage_raw.get("completion_tokens", 0)),
        )
        parsed = json.loads(raw_content)
        if not isinstance(parsed, dict):
            raise ValueError("Model adapter response must be a JSON object")
        return parsed, usage

    def digest_inbox_item(self, item: dict[str, Any]) -> DigestOutput:
        system = (
            "Extract structured memories, records, and standing intents from an inbox item. "
            "Return JSON with keys: memories (list), records (list), intents (list), summary (str). "
            "For bill records, use integer amount_cents and tx_type in expense/refund/income/internal_transfer."
        )
        parsed, usage = self._chat_json(system, json.dumps(item, ensure_ascii=False))
        return DigestOutput(
            memories=list(parsed.get("memories", [])),
            records=list(parsed.get("records", [])),
            intents=list(parsed.get("intents", [])),
            summary=str(parsed.get("summary", "")),
            usage=usage,
        )

    def consolidate_memories(
        self,
        candidates: list[dict[str, Any]],
        current_memory_md: str,
        current_profile_md: str,
    ) -> ConsolidationOutput:
        system = (
            "Review trusted memory candidates against current MEMORY.md and PROFILE.md. "
            "Return JSON with keys: proposals (list of {action: add|patch|remove, target, content, old_text, reason}), "
            "dream_summary (str)."
        )
        user = json.dumps(
            {
                "candidates": candidates,
                "current_memory_md": current_memory_md,
                "current_profile_md": current_profile_md,
            },
            ensure_ascii=False,
        )
        parsed, usage = self._chat_json(system, user)
        proposals = [
            ConsolidationProposal(
                action=str(p["action"]),
                target=str(p.get("target", "MEMORY.md")),
                content=p.get("content"),
                old_text=p.get("old_text"),
                reason=str(p.get("reason", "")),
                source_entry_ids=list(p.get("source_entry_ids", [])),
            )
            for p in parsed.get("proposals", [])
            if isinstance(p, dict) and p.get("action") in {"add", "patch", "remove"}
        ]
        return ConsolidationOutput(
            proposals=proposals,
            dream_summary=str(parsed.get("dream_summary", "")),
            usage=usage,
        )
