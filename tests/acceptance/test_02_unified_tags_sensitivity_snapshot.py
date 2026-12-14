"""Contract 2: Unified brain (work + life), soft tags, sensitivity filtering, frozen snapshot & budgets."""

from __future__ import annotations

from pathlib import Path

import pytest

from onebrain.brain import BudgetExceededError, OneBrain


def test_unified_brain_cross_domain_friday_dinner_check(tmp_path: Path) -> None:
    brain = OneBrain(tmp_path)
    brain.init_workspace()
    try:
        brain.memory_add(
            "周五晚上 19:00 有海外发版上线评审会，不能缺席",
            tags=["work", "release"],
            sensitivity="normal",
        )
        brain.memory_add(
            "本周胃不舒服，周五晚上聚餐需要忌辣、选清淡菜系",
            tags=["life", "health"],
            sensitivity="normal",
        )

        hits = brain.memory_search("周五晚上", max_sensitivity="normal")
        contents = " ".join(h["content"] for h in hits)
        assert "发版" in contents
        assert "忌辣" in contents
    finally:
        brain.close()


def test_sensitivity_enforcement_zero_leakage(tmp_path: Path) -> None:
    brain = OneBrain(tmp_path)
    brain.init_workspace()
    try:
        (tmp_path / "PROFILE.md").write_text(
            "# Profile\n"
            "- 偏好简短直接回复\n"
            "- 银行总存款 980000 元 <!-- sensitivity: private -->\n"
            "- 公司核心并购代号 Project-Zeta <!-- sensitivity: confidential -->\n",
            encoding="utf-8",
        )
        brain.memory_add("常规日程：每周二早上有同步会", tags=["work"], sensitivity="normal")
        brain.memory_add(
            "体检尿酸值 460 需要控制嘌呤", tags=["life", "health"], sensitivity="private"
        )
        brain.memory_add("核心客户底价 88 万不可外泄", tags=["work"], sensitivity="confidential")

        snap_normal = brain.get_bootstrap_context(max_sensitivity="normal")
        assert "偏好简短直接回复" in snap_normal["prompt"]
        assert "980000" not in snap_normal["prompt"]
        assert "Project-Zeta" not in snap_normal["prompt"]

        snap_private = brain.get_bootstrap_context(max_sensitivity="private")
        assert "980000" in snap_private["prompt"]
        assert "Project-Zeta" not in snap_private["prompt"]

        res_normal = brain.memory_search("尿酸", max_sensitivity="normal")
        assert res_normal == []
        res_conf = brain.memory_search("底价", max_sensitivity="private")
        assert res_conf == []
        res_all = brain.memory_search("底价", max_sensitivity="confidential")
        assert len(res_all) == 1
    finally:
        brain.close()


def test_frozen_snapshot_and_hard_char_budget_error(tmp_path: Path) -> None:
    brain = OneBrain(tmp_path, profile_char_limit=120, memory_char_limit=120)
    brain.init_workspace()
    try:
        snap1 = brain.get_bootstrap_context(session_id="s-frozen")
        # Mid-session memory write MUST NOT mutate the frozen snapshot for the same session
        brain.memory_add("会话中途新增的一条记忆", tags=["life"], session_id="s-frozen")
        snap2 = brain.get_bootstrap_context(session_id="s-frozen")
        assert snap1["prompt"] == snap2["prompt"]

        # Exceeding PROFILE.md budget MUST raise BudgetExceededError (never silently truncate)
        (tmp_path / "PROFILE.md").write_text("超长档案" * 60, encoding="utf-8")
        with pytest.raises(BudgetExceededError):
            brain.get_bootstrap_context(session_id="s-new")
    finally:
        brain.close()
