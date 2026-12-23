import asyncio
import json
from datetime import datetime, timedelta, timezone

from src.models import SourceType, TwitterConfig
from src.scrapers.twitter_glasser import TwitterGlasserScraper, batch_users

NOW = datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc)
SINCE = NOW - timedelta(hours=24)


def _row(tid, author, hours_ago, likes=10, text="New model is out", **extra):
    r = {
        "id": str(tid), "url": f"https://x.com/{author}/status/{tid}", "text": text,
        "created": (NOW - timedelta(hours=hours_ago)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "author": author, "author_name": author.title(), "likes": likes, "replies": 1,
        "reposts": 2, "views": 100, "is_reply": False, "is_repost": False,
    }
    r.update(extra)
    return r


def _run(rows, cursor=None, http=200, status="COMPLETED"):
    return json.dumps({
        "status": status, "provider_response": {"http_status": http},
        "output": {"rows": rows, "next_cursor": cursor, "data": {}},
    })


def _scraper(pages, calls, **cfg):
    """pages: callable(body) -> (code, stdout, stderr)."""
    async def runner(args):
        body = json.loads(args[args.index("-i") + 1])
        calls.append(body)
        return pages(body)

    base = {"mode": "glasser", "users": ["acme", "beta"], "category": "x"}
    base.update(cfg)
    return TwitterGlasserScraper(TwitterConfig(**base), runner=runner)


def test_batch_users_respects_query_limit():
    users = [f"user{i:03d}_longhandle" for i in range(60)]
    queries = batch_users(users, "since:2026-12-22 -filter:replies")
    assert len(queries) > 1
    assert all(len(q) <= 450 for q in queries)
    joined = " ".join(queries)
    assert all(f"from:{u}" in joined for u in users)


def test_fetch_filters_and_parses(monkeypatch):
    monkeypatch.setenv("GLASSER_API_KEY", "test")
    rows = [
        _row(1, "acme", 2),
        _row(2, "acme", 3, is_reply=True),
        _row(3, "beta", 4, is_repost=True),
        _row(4, "beta", 30),  # older than the window
        _row(5, "beta", 5, likes=99),
    ]
    calls = []
    scraper = _scraper(lambda body: (0, _run(rows), ""), calls)
    result = asyncio.run(scraper.fetch(SINCE))

    assert result.status == "success"
    assert sorted(i.metadata["tweet_id"] for i in result.items) == ["1", "5"]
    item = next(i for i in result.items if i.metadata["tweet_id"] == "5")
    assert item.source_type == SourceType.TWITTER
    assert item.id == "twitter:tweet:5"
    assert item.metadata["favorite_count"] == 99
    assert item.metadata["category"] == "x"
    assert calls[0]["query"] == "(from:acme OR from:beta) since:2026-12-22 -filter:replies"


def test_pages_until_window_is_covered(monkeypatch):
    monkeypatch.setenv("GLASSER_API_KEY", "test")
    calls = []

    def pages(body):
        if "cursor" not in body:
            return 0, _run([_row(1, "acme", 1)], cursor="c1"), ""
        if body["cursor"] == "c1":
            return 0, _run([_row(2, "beta", 20), _row(3, "beta", 26)], cursor="c2"), ""
        raise AssertionError("should stop once the window is covered")

    result = asyncio.run(_scraper(pages, calls).fetch(SINCE))
    assert sorted(i.metadata["tweet_id"] for i in result.items) == ["1", "2"]
    assert len(calls) == 2


def test_fetch_limit_keeps_most_liked_per_author(monkeypatch):
    monkeypatch.setenv("GLASSER_API_KEY", "test")
    rows = [_row(i, "acme", i, likes=i * 10) for i in range(1, 7)] + [_row(9, "beta", 1)]
    calls = []
    result = asyncio.run(_scraper(lambda b: (0, _run(rows), ""), calls, fetch_limit=2).fetch(SINCE))
    ids = sorted(i.metadata["tweet_id"] for i in result.items)
    assert ids == ["5", "6", "9"]


def test_keyword_failure_keeps_user_results(monkeypatch):
    monkeypatch.setenv("GLASSER_API_KEY", "test")
    calls = []

    def pages(body):
        if body["query"].startswith("(from:"):
            return 0, _run([_row(1, "acme", 1)]), ""
        return 1, "", "insufficient balance"

    result = asyncio.run(_scraper(pages, calls, keywords=["ai video"]).fetch(SINCE))
    assert result.status == "partial_failure"
    assert len(result.items) == 1
    assert "insufficient balance" in result.failures["search:ai video"]


def test_missing_key_is_reported(monkeypatch):
    monkeypatch.delenv("GLASSER_API_KEY", raising=False)
    calls = []
    result = asyncio.run(_scraper(lambda b: (0, _run([]), ""), calls).fetch(SINCE))
    assert result.status == "failure"
    assert "credentials" in result.failures
    assert calls == []


def test_user_routes_fetch_extra_accounts_with_their_own_profile(monkeypatch):
    monkeypatch.setenv("GLASSER_API_KEY", "test")
    rows = [_row(1, "acme", 2), _row(2, "Bozhou_AI", 3)]
    calls = []
    scraper = _scraper(
        lambda body: (0, _run(rows), ""),
        calls,
        profile=["x-hot", "casual-games"],
        user_routes=[{"users": ["@bozhou_ai", "acme"], "profile": ["growth-radar"]}],
    )
    result = asyncio.run(scraper.fetch(SINCE))

    user_query = calls[0]["query"]
    assert "from:bozhou_ai" in user_query
    assert user_query.count("from:acme") == 1  # already listed, not added twice
    profiles = {i.metadata["screen_name"]: i.profile for i in result.items}
    assert profiles == {"acme": ["growth-radar"], "Bozhou_AI": ["growth-radar"]}


def test_unrouted_accounts_keep_the_source_profile(monkeypatch):
    monkeypatch.setenv("GLASSER_API_KEY", "test")
    calls = []
    scraper = _scraper(
        lambda body: (0, _run([_row(1, "beta", 2)]), ""),
        calls,
        profile="x-hot",
        user_routes=[{"users": ["bozhou_ai"], "profile": "growth-radar"}],
    )
    result = asyncio.run(scraper.fetch(SINCE))
    assert [i.profile for i in result.items] == ["x-hot"]
