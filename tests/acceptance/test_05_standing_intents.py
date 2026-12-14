"""Contract 5: Standing Intents state machine (zero-LLM keyword/CJK/time matching, cooldown, max_fires, expiry)."""

from __future__ import annotations

from pathlib import Path

from onebrain.brain import OneBrain


def test_standing_intents_lifecycle_cooldown_budget_and_expiry(tmp_path: Path) -> None:
    brain = OneBrain(tmp_path)
    brain.init_workspace()
    try:
        t0 = 1_700_000_000.0
        # Work event-based intent with CJK keyword
        work_intent = brain.intent_create(
            title="发版前检查灰度回滚",
            content="每次聊到发版或上线前，提醒检查灰度回滚预案",
            trigger_type="event",
            keywords=["发版", "release"],
            tags=["work"],
            cooldown_seconds=86400,
            max_fires=2,
            expires_at=t0 + 10 * 86400,
        )
        # Life time-based intent
        rent_intent = brain.intent_create(
            title="周五交房租",
            content="记得给房东转账房租 5500 元",
            trigger_type="time",
            trigger_at=t0 + 3600,
            tags=["life"],
            sensitivity="private",
            max_fires=1,
            expires_at=t0 + 5 * 86400,
        )
        # Already expired intent
        expired_intent = brain.intent_create(
            title="已过期提醒",
            content="过期测试",
            trigger_type="event",
            keywords=["过期测试"],
            expires_at=t0 - 10,
        )

        # 1st match triggers work intent (CJK substring match without spaces)
        hits1 = brain.intent_match("今天下午准备发版了", now=t0)
        assert [h["id"] for h in hits1] == [work_intent["id"]]

        # Within 24h cooldown (and before rent_intent's trigger_at=t0+3600) -> MUST NOT fire work_intent again
        hits_cool = brain.intent_match("再确认一下发版步骤", now=t0 + 1800)
        assert work_intent["id"] not in [h["id"] for h in hits_cool]

        # At t0 + 3600, private rent_intent fires only when sensitivity allows private
        hits_normal = brain.intent_match("随便聊聊", now=t0 + 3600, max_sensitivity="normal")
        assert rent_intent["id"] not in [h["id"] for h in hits_normal]
        hits_priv = brain.intent_match("随便聊聊", now=t0 + 3600, max_sensitivity="private")
        assert rent_intent["id"] in [h["id"] for h in hits_priv]

        # After 24h cooldown -> 2nd fire succeeds (reaches max_fires=2)
        hits2 = brain.intent_match("Prepare release notes", now=t0 + 86400 + 10)
        assert work_intent["id"] in [h["id"] for h in hits2]

        # After another 24h -> max_fires exhausted, MUST NOT fire 3rd time
        hits3 = brain.intent_match("准备发版", now=t0 + 2 * 86400 + 20)
        assert work_intent["id"] not in [h["id"] for h in hits3]

        # Expired intent never fires
        hits_exp = brain.intent_match("过期测试", now=t0)
        assert expired_intent["id"] not in [h["id"] for h in hits_exp]

        # Explicit cancellation works
        cancelled = brain.intent_update_status(work_intent["id"], "cancelled")
        assert cancelled["status"] == "cancelled"
    finally:
        brain.close()
