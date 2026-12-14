"""Pluggable Scenario Packs registry and built-in reference packs (meeting + bill)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class ScenarioPack:
    name: str
    domain: str
    category: str  # "work" | "life" | "custom"
    description: str
    validate: Callable[[dict[str, Any], dict[str, Any]], tuple[dict[str, Any], dict[str, Any]]]
    aggregate: Callable[[list[dict[str, Any]]], dict[str, Any]]
    skill_snippet: str


_PACK_REGISTRY: dict[str, ScenarioPack] = {}


def register_pack(pack: ScenarioPack) -> None:
    _PACK_REGISTRY[pack.domain] = pack


def get_pack(domain: str) -> ScenarioPack | None:
    return _PACK_REGISTRY.get(domain)


def list_registered_packs() -> list[dict[str, Any]]:
    return [
        {
            "name": p.name,
            "domain": p.domain,
            "category": p.category,
            "description": p.description,
            "skill_snippet": p.skill_snippet,
        }
        for p in _PACK_REGISTRY.values()
    ]


# --- Built-in Work Pack: meeting --------------------------------------------


def _validate_meeting(
    payload: dict[str, Any], metrics: dict[str, Any]
) -> tuple[dict[str, Any], dict[str, Any]]:
    attendees = payload.get("attendees", [])
    decisions = payload.get("decisions", [])
    action_items = payload.get("action_items", [])
    if not isinstance(attendees, list):
        raise ValueError("meeting payload.attendees must be a list")
    if not isinstance(decisions, list):
        raise ValueError("meeting payload.decisions must be a list")
    if not isinstance(action_items, list):
        raise ValueError("meeting payload.action_items must be a list")
    normalized_items: list[dict[str, Any]] = []
    open_count = 0
    for item in action_items:
        if not isinstance(item, dict) or not item.get("task"):
            raise ValueError("Each meeting action_item must be a dict containing 'task'")
        done = bool(item.get("done", False))
        if not done:
            open_count += 1
        normalized_items.append(
            {
                "owner": str(item.get("owner", "me")),
                "task": str(item["task"]),
                "done": done,
            }
        )
    out_payload = {
        **payload,
        "attendees": [str(a) for a in attendees],
        "decisions": [str(d) for d in decisions],
        "action_items": normalized_items,
    }
    out_metrics = {
        **metrics,
        "decision_count": len(decisions),
        "open_action_items": open_count,
    }
    return out_payload, out_metrics


def _aggregate_meetings(rows: list[dict[str, Any]]) -> dict[str, Any]:
    total_meetings = len(rows)
    total_decisions = 0
    open_actions: list[dict[str, Any]] = []
    for row in rows:
        payload = row.get("payload", {})
        total_decisions += len(payload.get("decisions", []))
        for item in payload.get("action_items", []):
            if not item.get("done", False):
                open_actions.append({"meeting": row.get("title", ""), **item})
    return {
        "total_meetings": total_meetings,
        "total_decisions": total_decisions,
        "open_action_items": len(open_actions),
        "open_items": open_actions,
    }


# --- Built-in Life Pack: bill -----------------------------------------------

_VALID_TX_TYPES = frozenset({"expense", "refund", "income", "internal_transfer"})


def _format_cents(cents: int) -> str:
    sign = "-" if cents < 0 else ""
    abs_cents = abs(cents)
    return f"{sign}{abs_cents // 100}.{abs_cents % 100:02d}"


def _validate_bill(
    payload: dict[str, Any], metrics: dict[str, Any]
) -> tuple[dict[str, Any], dict[str, Any]]:
    raw_cents = payload.get("amount_cents")
    if isinstance(raw_cents, bool) or not isinstance(raw_cents, int):
        raise ValueError(
            "bill payload.amount_cents must be an exact integer (cents); floats are forbidden"
        )
    if raw_cents < 0:
        raise ValueError("bill payload.amount_cents must be non-negative")
    tx_type = str(payload.get("tx_type", "expense")).strip().lower()
    if tx_type not in _VALID_TX_TYPES:
        raise ValueError(f"bill payload.tx_type must be one of {sorted(_VALID_TX_TYPES)}")
    currency = str(payload.get("currency", "CNY")).upper()
    category = str(payload.get("category", "未分类"))
    channel = str(payload.get("channel", "manual"))

    out_payload = {
        **payload,
        "amount_cents": raw_cents,
        "tx_type": tx_type,
        "currency": currency,
        "category": category,
        "channel": channel,
    }
    out_metrics = {
        **metrics,
        "amount_cents": raw_cents,
    }
    return out_payload, out_metrics


def _aggregate_bills(rows: list[dict[str, Any]]) -> dict[str, Any]:
    gross_expense_cents = 0
    refund_cents = 0
    income_cents = 0
    internal_transfer_cents = 0
    by_category_cents: dict[str, int] = {}

    for row in rows:
        payload = row.get("payload", {})
        cents = int(payload.get("amount_cents", 0))
        tx_type = str(payload.get("tx_type", "expense"))
        category = str(payload.get("category", "未分类"))
        if tx_type == "expense":
            gross_expense_cents += cents
            by_category_cents[category] = by_category_cents.get(category, 0) + cents
        elif tx_type == "refund":
            refund_cents += cents
            by_category_cents[category] = by_category_cents.get(category, 0) - cents
        elif tx_type == "income":
            income_cents += cents
        elif tx_type == "internal_transfer":
            internal_transfer_cents += cents

    net_expense_cents = gross_expense_cents - refund_cents
    return {
        "record_count": len(rows),
        "gross_expense_cents": gross_expense_cents,
        "refund_cents": refund_cents,
        "net_expense_cents": net_expense_cents,
        "net_expense_display": _format_cents(net_expense_cents),
        "income_cents": income_cents,
        "internal_transfer_cents": internal_transfer_cents,
        "by_category_cents": by_category_cents,
    }


def register_builtin_packs() -> None:
    register_pack(
        ScenarioPack(
            name="meeting",
            domain="meeting",
            category="work",
            description="Work meeting decisions, attendees, and open action-item tracker.",
            validate=_validate_meeting,
            aggregate=_aggregate_meetings,
            skill_snippet="Use record_add(domain='meeting') to log attendees, decisions, and action_items.",
        )
    )
    register_pack(
        ScenarioPack(
            name="bill",
            domain="bill",
            category="life",
            description="Personal expense/refund/income ledger with exact integer-cent math and cross-channel deduplication.",
            validate=_validate_bill,
            aggregate=_aggregate_bills,
            skill_snippet="Use record_add(domain='bill') with integer amount_cents, tx_type, and optional dedup_key.",
        )
    )


register_builtin_packs()
