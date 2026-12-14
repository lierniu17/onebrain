"""Contract 7: Pure Kernel Mode (0 API key), Self-Digest Mode (Fake ModelAdapter), circuit breaker & audit logs."""

from __future__ import annotations

from pathlib import Path

import pytest

from onebrain.adapters import ConsolidationOutput, DigestOutput, ModelUsage
from onebrain.brain import OneBrain


class _FakeDigestAdapter:
    def __init__(self) -> None:
        self.calls = 0

    def digest_inbox_item(self, item: dict[str, object]) -> DigestOutput:
        self.calls += 1
        return DigestOutput(
            memories=[
                {"content": "老张下周三去上海出差", "tags": ["work", "people"], "importance": 6}
            ],
            records=[
                {
                    "domain": "bill",
                    "title": "和老张火锅",
                    "tags": ["life", "food"],
                    "payload": {"amount_cents": 24000, "currency": "CNY", "tx_type": "expense"},
                }
            ],
            intents=[
                {
                    "title": "明晚买猫粮",
                    "content": "记得下单猫粮",
                    "trigger_type": "event",
                    "keywords": ["猫粮"],
                    "tags": ["life"],
                }
            ],
            summary="Parsed dinner bill, travel note, and cat food reminder.",
            usage=ModelUsage(tokens_in=500, tokens_out=150),
        )

    def consolidate_memories(
        self,
        candidates: list[dict[str, object]],
        current_memory_md: str,
        current_profile_md: str,
    ) -> ConsolidationOutput:
        self.calls += 1
        return ConsolidationOutput(
            proposals=[],
            dream_summary="Clean sweep",
            usage=ModelUsage(tokens_in=300, tokens_out=50),
        )


def test_pure_kernel_mode_runs_without_any_api_keys(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for var in ("OPENAI_API_KEY", "DEEPSEEK_API_KEY", "ANTHROPIC_API_KEY", "ONEBRAIN_API_KEY"):
        monkeypatch.delenv(var, raising=False)

    brain = OneBrain(tmp_path, model_adapter=None)
    brain.init_workspace()
    try:
        inbox = brain.inbox_submit(content="刚买咖啡 28 元", channel="ios_shortcut")
        assert inbox["status"] == "pending"
        brain.memory_add("无模型纯内核模式下记忆写入正常", tags=["work"])
        hits = brain.memory_search("纯内核")
        assert len(hits) == 1
    finally:
        brain.close()


def test_self_digest_mode_circuit_breaker_anti_loop_and_audit_logs(tmp_path: Path) -> None:
    adapter = _FakeDigestAdapter()
    brain = OneBrain(
        tmp_path,
        model_adapter=adapter,
        max_calls_per_hour=2,
        max_calls_per_day=2,
        max_tokens_per_day=10_000,
    )
    brain.init_workspace()
    try:
        # 1st inbox item digests cleanly into memory + bill + intent
        r1 = brain.inbox_submit(
            content="刚跟老张吃火锅花了 240，他下周三去上海出差，顺便提醒我明晚买猫粮",
            idempotency_key="voice-1",
        )
        assert r1["status"] == "digested"
        assert adapter.calls == 1
        assert brain.memory_search("老张")
        assert (
            brain.record_query(domain="bill", aggregate=True)["aggregation"]["net_expense_cents"]
            == 24000
        )
        assert brain.intent_match("超市买猫粮")

        # Self-loop header MUST be rejected before invoking adapter
        loop_res = brain.inbox_submit(
            content="OneBrain 自动提醒邮件回流",
            idempotency_key="loop-1",
            headers={"X-OneBrain-Loop-Guard": "1"},
        )
        assert loop_res["status"] == "deferred"
        assert adapter.calls == 1

        # 2nd call consumes remaining budget
        r2 = brain.inbox_submit(content="第二条测试信息", idempotency_key="voice-2")
        assert r2["status"] == "digested"
        assert adapter.calls == 2

        # 3rd call hits circuit breaker -> degrades to deferred, adapter NOT called, audit logged
        r3 = brain.inbox_submit(content="第三条应触发熔断", idempotency_key="voice-3")
        assert r3["status"] == "deferred"
        assert adapter.calls == 2

        logs = brain.get_audit_logs(limit=20)
        assert any(log["status"] == "circuit_open" for log in logs)
    finally:
        brain.close()
