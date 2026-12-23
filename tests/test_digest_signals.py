import asyncio
import json
from datetime import date, datetime, timezone

from src.ai.summarizer import DailySummarizer, _signal_blocks
from src.models import (
    AyiRadarSignalConfig,
    ClassificationResult,
    ContentAnalysis,
    ContentItem,
    NewTermsConfig,
    ProcessingResult,
    SourceType,
    TopicHistoryConfig,
)
from src.processing import ayi_radar, new_terms, topic_history


def make_item(n, score=7.0, url=None, profile="ai-creator"):
    return ContentItem(
        id=f"rss:item:{n}",
        source_type=SourceType.RSS,
        title=f"Story {n}",
        url=url or f"https://example.com/{n}",
        published_at=datetime(2026, 12, 23, tzinfo=timezone.utc),
        processing=ProcessingResult(
            classification=ClassificationResult(profile=profile, method="source_override"),
            analysis=ContentAnalysis(score=score, reason="r", summary=f"summary {n}", tags=["t"]),
        ),
    )


def fake_complete(response, calls):
    async def complete(**kwargs):
        calls.append(kwargs)
        return response if isinstance(response, str) else json.dumps(response)
    return complete


TOPICS = [
    {"title": "Seedance 2.6", "heat": 94, "stage": "golden", "hoursLeft": 17.4,
     "coveredCount": 2, "angles": [{"angle": "实测对比", "hint": "和 2.5 比"}, {"angle": ""}]},
    {"title": "Old repo", "heat": 60, "stage": "cooling", "hoursLeft": 0, "coveredCount": 9, "angles": []},
]


def test_parse_matches_ignores_out_of_range_and_repeat_items():
    response = json.dumps({"matches": [
        {"topic": 1, "items": [1, 9, "2"]},
        {"topic": 5, "items": [2]},
        {"topic": 2, "items": [1, 3]},
    ]})
    assert ayi_radar.parse_matches(response, topic_count=2, item_count=3) == {0: 0, 2: 1}


def test_apply_signal_annotates_and_bonuses_golden_topics_once():
    items = [make_item(1, 6.0), make_item(2, 7.0), make_item(3, 2.0)]
    calls = []
    complete = fake_complete({"matches": [{"topic": 1, "items": [1]}, {"topic": 2, "items": [2]}]}, calls)
    config = AyiRadarSignalConfig(enabled=True, score_bonus=0.5)

    def run():
        return asyncio.run(ayi_radar.apply_signal(
            items, config=config, complete=complete,
            is_candidate=lambda i: i.processing.analysis.score >= 5, topics=TOPICS,
        ))

    assert run() == 2
    assert "Story 3" not in calls[0]["user"]  # below the candidate cut
    first, second = items[0], items[1]
    assert first.processing.analysis.score == 6.5
    assert first.metadata["ayi_radar"] == {
        "title": "Seedance 2.6", "heat": 94, "stage": "golden", "hours_left": 17,
        "covered": 2, "angles": [{"angle": "实测对比", "hint": "和 2.5 比"}],
    }
    assert second.processing.analysis.score == 7.0  # not golden, no bonus
    assert second.metadata["ayi_radar"]["stage"] == "cooling"

    run()  # a second selection pass must not stack the bonus
    assert first.processing.analysis.score == 6.5


def test_apply_signal_survives_fetch_failure(monkeypatch):
    async def boom(config):
        raise OSError("offline")
    monkeypatch.setattr(ayi_radar, "fetch_topics", boom)
    items = [make_item(1)]
    calls = []
    matched = asyncio.run(ayi_radar.apply_signal(
        items, config=AyiRadarSignalConfig(enabled=True),
        complete=fake_complete("{}", calls), is_candidate=lambda i: True,
    ))
    assert matched == 0 and calls == [] and "ayi_radar" not in items[0].metadata


def test_topic_history_marks_continuing_stories_and_survives_reruns(tmp_path):
    config = TopicHistoryConfig(enabled=True, path=str(tmp_path / "h.json"))
    calls = []
    day1 = [make_item(1), make_item(2)]
    asyncio.run(topic_history.track(day1, date(2026, 12, 21), config=config,
                                    complete=fake_complete({"matches": []}, calls)))
    assert all("topic_history" not in i.metadata for i in day1)
    assert calls == []  # nothing earlier to match against

    # Day 2: item 1 again by URL (with tracking query), a new URL for story 2 via AI, one new story.
    day2 = [make_item(1, url="https://example.com/1?utm_source=x"), make_item(5), make_item(6)]
    complete = fake_complete({"matches": [{"item": 1, "story": 2}]}, calls)
    assert asyncio.run(topic_history.track(day2, date(2026, 12, 22), config=config, complete=complete)) == 2
    assert day2[0].metadata["topic_history"] == {"first_seen": "2026-12-21", "days": 2}
    assert day2[1].metadata["topic_history"] == {"first_seen": "2026-12-21", "days": 2}
    assert "topic_history" not in day2[2].metadata
    assert "Story 1" not in calls[-1]["user"].split("Today's items:")[1]  # URL match skips AI

    # Rerunning day 2 must not add a third day or duplicate the new story.
    rerun = [make_item(1, url="https://example.com/1"), make_item(6)]
    asyncio.run(topic_history.track(rerun, date(2026, 12, 22), config=config,
                                    complete=fake_complete({"matches": []}, calls)))
    assert rerun[0].metadata["topic_history"]["days"] == 2
    assert "topic_history" not in rerun[1].metadata
    stories = json.loads((tmp_path / "h.json").read_text())["stories"]
    assert len(stories) == 3


def test_topic_history_drops_old_stories(tmp_path):
    config = TopicHistoryConfig(enabled=True, path=str(tmp_path / "h.json"), retain_days=5)
    asyncio.run(topic_history.track([make_item(1)], date(2026, 12, 1), config=config))
    asyncio.run(topic_history.track([make_item(2)], date(2026, 12, 20), config=config))
    stories = json.loads((tmp_path / "h.json").read_text())["stories"]
    assert [s["title"] for s in stories] == ["Story 2"]


def test_new_terms_export_normalizes_dedups_and_caps(tmp_path):
    config = NewTermsConfig(enabled=True, directory=str(tmp_path), max_terms=2)
    items = [make_item(1), make_item(2)]
    response = {"terms": [
        {"term": "  Seedance  2.6 ", "item": 2, "why": "新版本"},
        {"term": "seedance 2.6", "item": 1},
        {"term": "x"},
        {"term": "Kling 4.5", "item": 7},
        {"term": "third"},
    ]}
    terms = asyncio.run(new_terms.export(items, date(2026, 12, 23), config=config,
                                         complete=fake_complete(response, [])))
    assert terms == [
        {"term": "seedance 2.6", "why": "新版本", "url": "https://example.com/2"},
        {"term": "kling 4.5", "why": ""},
    ]
    latest = json.loads((tmp_path / "latest.json").read_text())
    assert latest == json.loads((tmp_path / "2026-12-23.json").read_text())
    assert latest["date"] == "2026-12-23" and len(latest["terms"]) == 2


def test_new_terms_failure_keeps_previous_latest(tmp_path):
    (tmp_path / "latest.json").write_text('{"date": "2026-12-22", "terms": []}')

    async def boom(**kwargs):
        raise RuntimeError("down")

    terms = asyncio.run(new_terms.export([make_item(1)], date(2026, 12, 23),
                                         config=NewTermsConfig(enabled=True, directory=str(tmp_path)),
                                         complete=boom))
    assert terms == []
    assert "2026-12-22" in (tmp_path / "latest.json").read_text()


def test_signal_blocks_render_in_digest():
    item = make_item(1)
    item.metadata["ayi_radar"] = {"title": "t", "heat": 94, "stage": "golden", "hours_left": 17,
                                  "covered": 0, "angles": [{"angle": "实测对比", "hint": "和 2.5 比"}]}
    item.metadata["topic_history"] = {"first_seen": "2026-12-21", "days": 3}
    blocks = dict(_signal_blocks(item.metadata, "zh"))
    assert blocks["中文创作者圈"] == (
        "AI增长社雷达也在追：热度 94，写作窗口还剩约 17 小时，已有 0 位社员写过。可写角度：实测对比（和 2.5 比）"
    )
    assert blocks["持续追踪"] == "首次上榜 12月21日，今天是第 3 天。"

    summary = asyncio.run(DailySummarizer().generate_summary([item], "2026-12-23", 10, language="zh"))
    assert "**「中文创作者圈」** AI 增长社雷达也在追：热度 94" in summary
    assert "**「持续追踪」** 首次上榜 12 月 21 日，今天是第 3 天。" in summary


def test_no_signal_blocks_without_metadata():
    assert _signal_blocks({}, "zh") == []
