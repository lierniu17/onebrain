"""Contract 3: FTS5 CJK & English search, valid_until expiry, cron demotion, project boost."""

from __future__ import annotations

import time
from pathlib import Path

from onebrain.brain import OneBrain


def test_fts5_cjk_and_english_search_with_tags(tmp_path: Path) -> None:
    brain = OneBrain(tmp_path)
    brain.init_workspace()
    try:
        brain.memory_add("去年在杭州买了一款蓝山咖啡豆味道很好", tags=["life", "coffee"])
        brain.memory_add("Use pytest with WAL mode for SQLite testing", tags=["work", "python"])

        cjk_short = brain.memory_search("咖啡")
        assert any("蓝山咖啡豆" in h["content"] for h in cjk_short)

        cjk_long = brain.memory_search("蓝山咖啡豆")
        assert any("杭州" in h["content"] for h in cjk_long)

        eng = brain.memory_search("SQLite", tags=["work"])
        assert len(eng) == 1
        assert "WAL mode" in eng[0]["content"]
    finally:
        brain.close()


def test_valid_until_expiry_filters_stale_ephemeral_memories(tmp_path: Path) -> None:
    brain = OneBrain(tmp_path)
    brain.init_workspace()
    try:
        now = time.time()
        brain.memory_add(
            "本周临时忌辣因为口腔溃疡",
            tags=["life", "health"],
            valid_until=now - 3600,
        )
        brain.memory_add(
            "长期偏好：平时喜欢微辣川菜",
            tags=["life", "diet"],
            valid_until=None,
        )

        active = brain.memory_search("辣", now=now)
        assert len(active) == 1
        assert "微辣川菜" in active[0]["content"]

        with_expired = brain.memory_search("辣", include_expired=True, now=now)
        assert len(with_expired) == 2
    finally:
        brain.close()


def test_cron_origin_demoted_below_owner_and_project_boost(tmp_path: Path) -> None:
    brain = OneBrain(tmp_path)
    brain.init_workspace()
    try:
        for i in range(5):
            brain.memory_add(
                f"定时巡检报告 #{i}：部署发布流程检查部署发布状态正常 部署发布",
                tags=["work"],
                origin="cron",
                importance=8,
            )
        brain.memory_add(
            "主仓库部署发布前务必先执行灰度回滚检查",
            tags=["work"],
            origin="owner",
            importance=5,
            project_key="github.com/me/onebrain",
        )

        hits = brain.memory_search(
            "部署发布",
            active_project="github.com/me/onebrain",
            limit=5,
        )
        assert hits, "Expected search hits"
        assert hits[0]["origin"] == "owner"
        assert "灰度回滚检查" in hits[0]["content"]
    finally:
        brain.close()
