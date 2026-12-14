"""Contract 6: Pluggable Scenario Packs (meeting work pack + bill life pack + custom domain)."""

from __future__ import annotations

from pathlib import Path

from onebrain.brain import OneBrain


def test_scenario_packs_registered_and_meeting_pack(tmp_path: Path) -> None:
    brain = OneBrain(tmp_path)
    brain.init_workspace()
    try:
        packs = {p["name"]: p for p in brain.list_packs()}
        assert "meeting" in packs
        assert "bill" in packs

        brain.record_add(
            domain="meeting",
            title="Q4 架构评审会",
            tags=["work", "architecture"],
            payload={
                "attendees": ["Alice", "Bob"],
                "decisions": ["Adopt SQLite WAL for OneBrain"],
                "action_items": [
                    {"owner": "Alice", "task": "补齐 FTS5 测试", "done": False},
                    {"owner": "Bob", "task": "准备发布文档", "done": True},
                ],
            },
        )
        res = brain.record_query(domain="meeting", aggregate=True)
        assert res["aggregation"]["total_meetings"] == 1
        assert res["aggregation"]["open_action_items"] == 1
    finally:
        brain.close()


def test_bill_pack_exact_integer_cents_dedup_refund_and_internal_transfer(tmp_path: Path) -> None:
    brain = OneBrain(tmp_path)
    brain.init_workspace()
    try:
        # 1. Expense: 35.10 + 19.90 = 55.00 (5500 cents — no float drift like 54.99999999999999)
        brain.record_add(
            domain="bill",
            title="美团午饭",
            tags=["life", "food"],
            dedup_key="wx:20261215:001",
            payload={
                "amount_cents": 3510,
                "currency": "CNY",
                "tx_type": "expense",
                "channel": "wechat",
                "category": "餐饮",
            },
        )
        # Duplicate cross-channel entry with same dedup_key MUST be deduplicated
        dup = brain.record_add(
            domain="bill",
            title="招行信用卡-财付通",
            tags=["life"],
            dedup_key="wx:20261215:001",
            payload={
                "amount_cents": 3510,
                "currency": "CNY",
                "tx_type": "expense",
                "channel": "cmb_card",
                "category": "餐饮",
            },
        )
        assert dup["deduplicated"] is True

        # 2. Taobao purchase 19.90 -> refunded 19.90 (net 0)
        brain.record_add(
            domain="bill",
            title="淘宝数据线",
            tags=["life", "shopping"],
            payload={
                "amount_cents": 1990,
                "currency": "CNY",
                "tx_type": "expense",
                "category": "日用",
            },
        )
        brain.record_add(
            domain="bill",
            title="淘宝数据线退款",
            tags=["life", "shopping"],
            payload={
                "amount_cents": 1990,
                "currency": "CNY",
                "tx_type": "refund",
                "category": "日用",
            },
        )
        # 3. Credit card repayment (internal transfer MUST be excluded from net expense)
        brain.record_add(
            domain="bill",
            title="招行信用卡还款",
            tags=["life"],
            payload={"amount_cents": 500000, "currency": "CNY", "tx_type": "internal_transfer"},
        )
        # 4. Another small expense 10.20 (1020 cents) -> total net expense MUST be exactly 4530 cents (45.30)
        brain.record_add(
            domain="bill",
            title="地铁通勤",
            tags=["life", "work"],
            payload={
                "amount_cents": 1020,
                "currency": "CNY",
                "tx_type": "expense",
                "category": "交通",
            },
        )

        res = brain.record_query(domain="bill", aggregate=True)
        agg = res["aggregation"]
        assert agg["net_expense_cents"] == 4530
        assert agg["net_expense_display"] == "45.30"
        assert agg["internal_transfer_cents"] == 500000
    finally:
        brain.close()


def test_custom_domain_works_without_schema_migration(tmp_path: Path) -> None:
    brain = OneBrain(tmp_path)
    brain.init_workspace()
    try:
        brain.record_add(
            domain="health_weight",
            title="晨起体重",
            tags=["life", "health"],
            sensitivity="private",
            metrics={"weight_kg": 68.4},
            payload={"note": "空腹"},
        )
        res = brain.record_query(domain="health_weight", max_sensitivity="private")
        assert len(res["records"]) == 1
        assert res["records"][0]["metrics"]["weight_kg"] == 68.4
    finally:
        brain.close()
