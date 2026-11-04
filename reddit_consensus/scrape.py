from __future__ import annotations

import json
import logging
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import httpx

from reddit_consensus.config import DEFAULT_DAYS, RAW_DIR, SUBREDDIT, USER_AGENT

logger = logging.getLogger(__name__)

PULLPUSH_SUBMISSION = "https://api.pullpush.io/reddit/search/submission"
PULLPUSH_COMMENT = "https://api.pullpush.io/reddit/search/comment"


def listing_json_url(subreddit: str) -> str:
    return f"https://www.reddit.com/r/{subreddit}/new.json"


@dataclass
class RedditPost:
    id: str
    title: str
    selftext: str
    author: str
    created_utc: float
    score: int
    num_comments: int
    url: str
    permalink: str
    source: str
    comments: list[dict[str, Any]] = field(default_factory=list)

    def full_text(self) -> str:
        parts = [self.title, self.selftext]
        for c in self.comments:
            parts.append(c.get("body") or "")
        return "\n".join(p for p in parts if p)


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _cutoff_ts(days: int) -> float:
    return time.time() - days * 86400


def _normalize_submission(raw: dict[str, Any], source: str) -> RedditPost:
    return RedditPost(
        id=str(raw.get("id") or raw.get("name", "").replace("t3_", "")),
        title=str(raw.get("title") or ""),
        selftext=str(raw.get("selftext") or raw.get("body") or ""),
        author=str(raw.get("author") or ""),
        created_utc=float(raw.get("created_utc") or 0),
        score=int(raw.get("score") or 0),
        num_comments=int(raw.get("num_comments") or 0),
        url=str(raw.get("url") or ""),
        permalink=str(raw.get("permalink") or ""),
        source=source,
    )


def fetch_listing_scrapling(
    *,
    days: int = DEFAULT_DAYS,
    limit_per_page: int = 100,
    max_pages: int = 20,
    subreddit: str = SUBREDDIT,
) -> list[RedditPost]:
    """Paginate r/<subreddit>/new.json using Scrapling Fetcher (curl_cffi)."""
    from scrapling.fetchers import Fetcher

    cutoff = _cutoff_ts(days)
    posts: list[RedditPost] = []
    after: str | None = None
    headers = {"User-Agent": USER_AGENT}
    base = listing_json_url(subreddit)

    for _ in range(max_pages):
        params: dict[str, str | int] = {
            "limit": limit_per_page,
            "raw_json": 1,
        }
        if after:
            params["after"] = after
        url = f"{base}?{urlencode(params)}"
        resp = Fetcher.get(url, headers=headers, timeout=30)
        if getattr(resp, "status", 0) != 200:
            logger.warning("Scrapling Reddit listing HTTP %s", getattr(resp, "status", "?"))
            break
        body = getattr(resp, "text", None) or ""
        if not body.strip():
            break
        try:
            payload = json.loads(body)
        except json.JSONDecodeError:
            logger.warning("Non-JSON Reddit response (blocked or login page)")
            break

        children = payload.get("data", {}).get("children") or []
        if not children:
            break

        oldest_in_page = None
        for child in children:
            data = child.get("data") or {}
            created = float(data.get("created_utc") or 0)
            oldest_in_page = created if oldest_in_page is None else min(oldest_in_page, created)
            if created < cutoff:
                continue
            posts.append(_normalize_submission(data, source="scrapling_reddit"))

        after = payload.get("data", {}).get("after")
        if not after:
            break
        if oldest_in_page is not None and oldest_in_page < cutoff:
            break
        time.sleep(1.2)

    return posts


def _get_with_retry(client: httpx.Client, url: str, params: dict[str, Any], attempts: int = 5) -> httpx.Response:
    delay = 1.0
    last: httpx.Response | None = None
    for attempt in range(attempts):
        last = client.get(url, params=params)
        if last.status_code != 429:
            last.raise_for_status()
            return last
        logger.warning("PullPush rate limited (429), retry %s/%s", attempt + 1, attempts)
        time.sleep(delay)
        delay = min(delay * 2, 30.0)
    if last is not None and last.status_code == 429:
        logger.error("PullPush still rate-limited after retries")
        return last
    assert last is not None
    last.raise_for_status()
    return last


def fetch_submissions_pullpush(
    *,
    days: int = DEFAULT_DAYS,
    size: int = 100,
    max_pages: int = 15,
    subreddit: str = SUBREDDIT,
) -> list[RedditPost]:
    """Archive fallback: PullPush submission search."""
    cutoff = int(_cutoff_ts(days))
    posts: list[RedditPost] = []
    before: int | None = None
    seen: set[str] = set()

    with httpx.Client(timeout=60.0, headers={"User-Agent": USER_AGENT}) as client:
        for _ in range(max_pages):
            params: dict[str, Any] = {
                "subreddit": subreddit,
                "size": size,
                "sort": "desc",
                "sort_type": "created_utc",
                "after": cutoff,
            }
            if before is not None:
                params["before"] = before
            resp = _get_with_retry(client, PULLPUSH_SUBMISSION, params)
            if resp.status_code == 429:
                break
            batch = resp.json().get("data") or []
            if not batch:
                break
            new_in_batch = 0
            for raw in batch:
                pid = str(raw.get("id") or "")
                if not pid or pid in seen:
                    continue
                seen.add(pid)
                posts.append(_normalize_submission(raw, source="pullpush_archive"))
                new_in_batch += 1
            if new_in_batch == 0:
                break
            oldest = min(int(p.get("created_utc") or 0) for p in batch)
            if before is not None and oldest >= before:
                break
            if oldest <= cutoff:
                break
            before = max(cutoff + 1, oldest - 1)
            time.sleep(1.5)

    posts.sort(key=lambda p: p.created_utc, reverse=True)
    return posts


def fetch_comments_pullpush(
    post_id: str,
    *,
    limit: int = 50,
) -> list[dict[str, Any]]:
    """Fetch comment bodies for a submission via PullPush."""
    link_id = post_id if post_id.startswith("t3_") else f"t3_{post_id}"
    out: list[dict[str, Any]] = []
    with httpx.Client(timeout=45.0, headers={"User-Agent": USER_AGENT}) as client:
        try:
            resp = _get_with_retry(
                client,
                PULLPUSH_COMMENT,
                {"link_id": link_id, "size": limit, "sort": "desc", "sort_type": "score"},
                attempts=3,
            )
        except httpx.HTTPError:
            return out
        for c in resp.json().get("data") or []:
            out.append(
                {
                    "id": c.get("id"),
                    "author": c.get("author"),
                    "body": c.get("body") or "",
                    "score": int(c.get("score") or 0),
                    "created_utc": c.get("created_utc"),
                }
            )
    return out


def attach_comments(posts: list[RedditPost], *, max_posts: int = 40, comments_per_post: int = 40) -> None:
    """Enrich top posts by engagement with archived comments."""
    ranked = sorted(posts, key=lambda p: p.score + p.num_comments * 2, reverse=True)
    for post in ranked[:max_posts]:
        if post.num_comments <= 0:
            continue
        post.comments = fetch_comments_pullpush(post.id, limit=comments_per_post)
        time.sleep(0.25)


def merge_posts(*groups: list[RedditPost]) -> list[RedditPost]:
    """Dedupe by post id, keeping the higher-engagement copy."""
    by_id: dict[str, RedditPost] = {}
    for group in groups:
        for p in group:
            existing = by_id.get(p.id)
            if existing is None:
                by_id[p.id] = p
            elif (p.score, p.num_comments) > (existing.score, existing.num_comments):
                by_id[p.id] = p
    return sorted(by_id.values(), key=lambda p: p.created_utc, reverse=True)


def scrape_subreddit(
    *,
    days: int = DEFAULT_DAYS,
    include_comments: bool = True,
    max_scrolls: int = 25,
    subreddit: str = SUBREDDIT,
    nfl_only: bool | None = None,
) -> tuple[list[RedditPost], dict[str, Any]]:
    """
    Scrape last N days from a subreddit.

    Primary: Scrapling StealthyFetcher on HTML (shreddit-post) — real scores.
    Fallbacks: RSS, then blocked JSON listing, then PullPush archive.

    For multi-sport subs (e.g. sportsbook), pass nfl_only=True (default when
    subreddit != nflbets) to keep NFL-looking posts only.
    """
    if nfl_only is None:
        nfl_only = subreddit.lower() != "nflbets"

    meta: dict[str, Any] = {
        "subreddit": subreddit,
        "days": days,
        "scraped_at": utc_now_iso(),
        "sources": [],
        "nfl_only": nfl_only,
    }

    from reddit_consensus.html_stealth import fetch_html_stealthy
    from reddit_consensus.rss import fetch_rss_scrapling

    html_posts = fetch_html_stealthy(days=days, max_scrolls=max_scrolls, subreddit=subreddit)
    if html_posts:
        meta["sources"].append("scrapling_html_stealthy")

    rss_posts: list[RedditPost] = []
    if len(html_posts) < 20:
        rss_posts = fetch_rss_scrapling(days=days, subreddit=subreddit)
        if rss_posts:
            meta["sources"].append("scrapling_rss")

    json_posts: list[RedditPost] = []
    if len(html_posts) + len(rss_posts) < 10:
        json_posts = fetch_listing_scrapling(days=days, subreddit=subreddit)
        if json_posts:
            meta["sources"].append("scrapling_reddit_json")

    archive_posts: list[RedditPost] = []
    if len(html_posts) + len(rss_posts) + len(json_posts) < 25:
        time.sleep(2.0)
        archive_posts = fetch_submissions_pullpush(days=days, subreddit=subreddit)
        if archive_posts:
            meta["sources"].append("pullpush_archive")

    by_id: dict[str, RedditPost] = {}
    priority = {
        "scrapling_html_stealthy": 4,
        "scrapling_reddit": 3,
        "scrapling_rss": 2,
        "pullpush_archive": 1,
    }

    def _prio(p: RedditPost) -> int:
        return priority.get(p.source, 0)

    for p in html_posts + json_posts + rss_posts + archive_posts:
        existing = by_id.get(p.id)
        if existing is None or _prio(p) > _prio(existing):
            by_id[p.id] = p
        elif _prio(p) == _prio(existing):
            if (p.score, p.num_comments) > (existing.score, existing.num_comments):
                by_id[p.id] = p

    cutoff = _cutoff_ts(days)
    posts: list[RedditPost] = []
    for p in by_id.values():
        # HTML stealth results are already window-filtered by fetch_html_stealthy.
        if p.source == "scrapling_html_stealthy":
            posts.append(p)
        elif p.created_utc >= cutoff:
            posts.append(p)
    posts.sort(key=lambda p: p.created_utc, reverse=True)
    meta["post_count_raw"] = len(posts)

    if nfl_only and posts:
        from reddit_consensus.nfl_filter import filter_nfl_posts

        before = len(posts)
        posts = filter_nfl_posts(posts)
        meta["post_count_pre_nfl_filter"] = before
        logger.info(
            "NFL filter r/%s: %s → %s posts",
            subreddit,
            before,
            len(posts),
        )

    if include_comments and posts:
        attach_comments(posts)

    meta["post_count"] = len(posts)
    meta["scrapling_html_count"] = len(html_posts)
    meta["scrapling_json_count"] = len(json_posts)
    meta["scrapling_rss_count"] = len(rss_posts)
    meta["archive_count"] = len(archive_posts)
    return posts, meta


def save_posts(
    posts: list[RedditPost],
    meta: dict[str, Any],
    *,
    days: int,
    filename: str | None = None,
) -> Path:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    if filename:
        path = RAW_DIR / filename
    else:
        sub = str(meta.get("subreddit") or SUBREDDIT)
        suffix = "" if sub == "nflbets" else f"_{sub}"
        if meta.get("nfl_only") and sub != "nflbets":
            suffix += "_nfl"
        path = RAW_DIR / f"posts_{days}d{suffix}.json"
    payload = {
        "meta": meta,
        "posts": [asdict(p) for p in posts],
    }
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return path


def load_posts(path: Path) -> tuple[list[RedditPost], dict[str, Any]]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    posts = [RedditPost(**p) for p in payload.get("posts") or []]
    return posts, payload.get("meta") or {}
