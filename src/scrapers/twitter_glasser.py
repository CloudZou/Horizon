"""Twitter scraper using Glasser (https://glasser.ai).

Uses Glasser's X post search (default ``x /search-posts``, $0.00065 per page,
empty searches free). Accounts are batched into ``(from:a OR from:b ...)``
queries, so a few calls cover the whole list; each keyword is one more
search. Calls go through the ``glasser`` CLI, which reads ``GLASSER_API_KEY``.
"""

import asyncio
import json
import logging
import os
import shutil
import uuid
from collections import defaultdict
from datetime import datetime, timezone
from html import unescape
from typing import Awaitable, Callable, List, Optional

from dateutil.parser import isoparse

from .base import BaseScraper, FetchResult
from ..models import ContentItem, SourceType, TwitterConfig

logger = logging.getLogger(__name__)

# (args) -> (returncode, stdout, stderr); swapped out in tests.
Runner = Callable[[List[str]], Awaitable[tuple[int, str, str]]]

_MAX_QUERY_CHARS = 450  # X search queries are limited to 512 characters


async def _run_cli(args: List[str], timeout: float = 90.0) -> tuple[int, str, str]:
    proc = await asyncio.create_subprocess_exec(
        *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        env={**os.environ, "NO_COLOR": "1"},
    )
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()
        raise TimeoutError(f"glasser timed out after {timeout:.0f}s")
    return proc.returncode, out.decode("utf-8", "replace"), err.decode("utf-8", "replace")


def batch_users(users: List[str], suffix: str) -> List[str]:
    """Group handles into ``(from:a OR from:b) <suffix>`` queries under the length limit."""
    queries, group = [], []
    for user in users:
        candidate = group + [user]
        query = "(" + " OR ".join(f"from:{u}" for u in candidate) + f") {suffix}"
        if group and len(query) > _MAX_QUERY_CHARS:
            queries.append("(" + " OR ".join(f"from:{u}" for u in group) + f") {suffix}")
            group = [user]
        else:
            group = candidate
    if group:
        queries.append("(" + " OR ".join(f"from:{u}" for u in group) + f") {suffix}")
    return queries


class TwitterGlasserScraper(BaseScraper):
    """Fetch recent X posts of configured accounts and keywords via Glasser."""

    def __init__(self, config: TwitterConfig, runner: Optional[Runner] = None):
        super().__init__(config, http_client=None)
        self.config = config
        self._runner = runner or _run_cli
        # handle (lowercase) -> profile route for accounts in user_routes
        self._routes = {
            user.strip().lstrip("@").lower(): route.profile
            for route in config.user_routes
            for user in route.users
            if user.strip()
        }

    async def fetch(self, since: datetime) -> FetchResult:
        result = FetchResult()
        if not self.config.enabled:
            return result

        users = [u.strip().lstrip("@") for u in self.config.users if u.strip()]
        listed = {u.lower() for u in users}
        for route in self.config.user_routes:
            for user in route.users:
                handle = user.strip().lstrip("@")
                if handle and handle.lower() not in listed:
                    users.append(handle)
                    listed.add(handle.lower())
        keywords = [k.strip() for k in self.config.keywords if k.strip()]
        if not users and not keywords:
            return result

        if not os.environ.get("GLASSER_API_KEY"):
            result.fail("credentials", ValueError("Missing environment variable: GLASSER_API_KEY"))
            return result
        if self._runner is _run_cli and not shutil.which("glasser"):
            result.fail("dependency", FileNotFoundError("glasser CLI not found (npm install -g @glasser-ai/cli)"))
            return result

        suffix = f"since:{since.astimezone(timezone.utc):%Y-%m-%d} -filter:replies"
        searches = [(f"users:{i + 1}", q) for i, q in enumerate(batch_users(users, suffix))]
        searches += [(f"search:{k}", f"{k} {suffix}") for k in keywords]

        sem = asyncio.Semaphore(3)

        async def one(query: str) -> List[ContentItem]:
            async with sem:
                return await self._search(query, since)

        await asyncio.gather(*(result.collect(label, one(q)) for label, q in searches))

        items = list({item.id: item for item in result.items}.values())
        # Keep each account's most-liked posts so one busy account cannot flood the digest.
        per_author = defaultdict(list)
        for item in items:
            per_author[item.metadata["screen_name"].lower()].append(item)
        limit = max(1, self.config.fetch_limit)
        result.items = [
            item
            for posts in per_author.values()
            for item in sorted(posts, key=lambda i: i.metadata["favorite_count"] or 0, reverse=True)[:limit]
        ]
        logger.info("Fetched %d tweets via Glasser.", len(result.items))
        return result

    async def _search(self, query: str, since: datetime) -> List[ContentItem]:
        items: List[ContentItem] = []
        cursor = None
        for _ in range(max(1, self.config.glasser_max_pages)):
            body = {"query": query, "limit": 100}
            if cursor:
                body["cursor"] = cursor
            output = await self._run(body)
            rows = output.get("rows") or []
            page = [i for i in (self._parse(r, since) for r in rows) if i]
            items.extend(page)
            cursor = output.get("next_cursor")
            oldest = min((self._created(r) for r in rows if self._created(r)), default=None)
            if not rows or not cursor or (oldest and oldest < since):
                break
        return items

    async def _run(self, body: dict) -> dict:
        args = [
            "glasser", "run",
            "-p", self.config.glasser_provider,
            "-e", self.config.glasser_endpoint,
            "-i", json.dumps(body),
            "--idempotency-key", str(uuid.uuid4()),
            "-j",
        ]
        code, out, err = await self._runner(args)
        if code != 0:
            msg = (err or out).strip().splitlines()
            raise RuntimeError(f"glasser exit {code}: {msg[-1][:300] if msg else 'no output'}")
        run = json.loads(out)
        if run.get("status") != "COMPLETED":
            raise RuntimeError(f"glasser run {run.get('status')}: {run.get('failure')}")
        http = (run.get("provider_response") or {}).get("http_status")
        if http and int(http) >= 400:
            raise RuntimeError(f"provider HTTP {http}")
        return run.get("output") or {}

    @staticmethod
    def _created(row: dict) -> Optional[datetime]:
        value = row.get("created")
        if not value:
            return None
        try:
            dt = isoparse(value)
        except (ValueError, TypeError):
            return None
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)

    def _parse(self, row: dict, since: datetime) -> Optional[ContentItem]:
        text = unescape(row.get("text") or "")
        tweet_id = str(row.get("id") or "")
        published_at = self._created(row)
        if not text or not tweet_id or published_at is None or published_at < since:
            return None
        if row.get("is_reply") or row.get("is_repost") or text.startswith("RT @"):
            return None

        screen_name = row.get("author") or "unknown"
        title_body = text[:50].replace("\n", " ").strip()
        if len(text) > 50:
            title_body += "..."

        return ContentItem(
            id=self._generate_id(SourceType.TWITTER.value, "tweet", tweet_id),
            source_type=SourceType.TWITTER,
            title=f"@{screen_name}: {title_body}",
            url=row.get("url") or f"https://x.com/{screen_name}/status/{tweet_id}",
            content=text,
            author=row.get("author_name") or screen_name,
            published_at=published_at,
            profile=self._routes.get(screen_name.lower(), self.config.profile),
            metadata={
                "tweet_id": tweet_id,
                "screen_name": screen_name,
                "conversation_id": tweet_id,
                "favorite_count": row.get("likes") or 0,
                "retweet_count": row.get("reposts") or 0,
                "reply_count": row.get("replies") or 0,
                "view_count": row.get("views"),
                "is_reply": False,
                "category": self.config.category,
            },
        )
