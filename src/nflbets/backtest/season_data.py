from __future__ import annotations

import logging
import time
from datetime import date, timedelta
from typing import Any

import httpx

from nflbets.ingest.nfl_stats import _events_to_game_rows, fetch_scoreboard

logger = logging.getLogger(__name__)

ARCTIC_POSTS = "https://arctic-shift.photon-reddit.com/api/posts/search"
USER_AGENT = "nflbets-reddit-consensus/0.1 (personal research)"


def iter_dates(start: date, end: date):
    cur = start
    while cur <= end:
        yield cur
        cur += timedelta(days=1)


def fetch_espn_games_between(start: date, end: date) -> list[dict[str, Any]]:
    """Pull ESPN scoreboards day-by-day for [start, end]."""
    by_id: dict[str, dict[str, Any]] = {}
    for day in iter_dates(start, end):
        stamp = day.strftime("%Y%m%d")
        try:
            payload = fetch_scoreboard(stamp)
        except Exception as exc:  # noqa: BLE001
            logger.warning("ESPN %s failed: %s", stamp, exc)
            time.sleep(0.2)
            continue
        for row in _events_to_game_rows(payload):
            by_id[row["game_id"]] = row
        time.sleep(0.12)
    games = sorted(by_id.values(), key=lambda g: g.get("kickoff") or "")
    logger.info("ESPN fetched %s unique games %s → %s", len(games), start, end)
    return games


def fetch_arctic_shift_posts(
    *,
    start: date,
    end: date,
    subreddit: str = "nflbets",
    chunk_days: int = 7,
    limit: int = 100,
    nfl_only: bool | None = None,
    max_pages_per_chunk: int = 80,
) -> list[Any]:
    """
    Historical subreddit submissions via Arctic Shift.

    Walks weekly chunks; paginates each chunk with `before=` (API returns newest-first).
    For multi-sport subs (sportsbook), set nfl_only=True (default when subreddit != nflbets).
    Returns RedditPost-like objects from reddit_consensus.scrape when available.
    """
    from reddit_consensus.scrape import RedditPost, _normalize_submission  # local package

    if nfl_only is None:
        nfl_only = subreddit.lower() != "nflbets"

    headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    by_id: dict[str, RedditPost] = {}
    chunk_start = start

    with httpx.Client(timeout=60.0, headers=headers) as client:
        while chunk_start <= end:
            chunk_end = min(chunk_start + timedelta(days=chunk_days - 1), end)
            after_bound = chunk_start.isoformat()
            before_bound: str | int = (chunk_end + timedelta(days=1)).isoformat()
            pages = 0
            soft_fails = 0
            while pages < max_pages_per_chunk and soft_fails < 12:
                params = {
                    "subreddit": subreddit,
                    "after": after_bound,
                    "before": before_bound,
                    "limit": limit,
                }
                try:
                    resp = client.get(ARCTIC_POSTS, params=params)
                except Exception as exc:  # noqa: BLE001
                    soft_fails += 1
                    wait = min(5 * soft_fails, 45)
                    logger.warning(
                        "Arctic Shift error %s–%s (%s/%s): %s; sleep %ss",
                        chunk_start,
                        chunk_end,
                        soft_fails,
                        12,
                        exc,
                        wait,
                    )
                    time.sleep(wait)
                    continue
                if resp.status_code == 429:
                    soft_fails += 1
                    logger.warning("Arctic Shift 429; sleeping 25s")
                    time.sleep(25)
                    continue
                if resp.status_code == 422 and "Timeout" in (resp.text or ""):
                    soft_fails += 1
                    wait = min(6 + soft_fails * 2, 30)
                    logger.warning(
                        "Arctic Shift timeout %s–%s; backing off %ss",
                        chunk_start,
                        chunk_end,
                        wait,
                    )
                    time.sleep(wait)
                    continue
                if resp.status_code >= 400:
                    logger.warning(
                        "Arctic Shift %s for %s–%s: %s",
                        resp.status_code,
                        chunk_start,
                        chunk_end,
                        resp.text[:160],
                    )
                    break
                soft_fails = 0
                pages += 1
                batch = resp.json().get("data") or []
                if not batch:
                    break
                new = 0
                oldest_ts = None
                for raw in batch:
                    pid = str(raw.get("id") or "")
                    if not pid or pid in by_id:
                        continue
                    post = _normalize_submission(raw, source="arctic_shift")
                    by_id[pid] = post
                    new += 1
                    ts = int(post.created_utc or 0)
                    oldest_ts = ts if oldest_ts is None else min(oldest_ts, ts)
                logger.info(
                    "Arctic r/%s %s→%s page %s: +%s (total %s)",
                    subreddit,
                    chunk_start,
                    chunk_end,
                    pages,
                    new,
                    len(by_id),
                )
                if len(batch) < limit or oldest_ts is None or new == 0:
                    break
                # Next page: everything older than current oldest
                before_bound = oldest_ts
                time.sleep(0.85)
            chunk_start = chunk_end + timedelta(days=1)
            time.sleep(0.6)

    posts = sorted(by_id.values(), key=lambda p: p.created_utc)
    logger.info(
        "Arctic Shift r/%s collected %s posts %s → %s",
        subreddit,
        len(posts),
        start,
        end,
    )
    if nfl_only and posts:
        from reddit_consensus.nfl_filter import filter_nfl_posts

        before = len(posts)
        posts = filter_nfl_posts(posts)
        logger.info("NFL filter r/%s: %s → %s posts", subreddit, before, len(posts))
    return posts


def fetch_arctic_shift_multi(
    *,
    start: date,
    end: date,
    subreddits: list[str],
    nfl_only_for: set[str] | None = None,
) -> tuple[list[Any], dict[str, int]]:
    """Fetch + merge several subs. Returns (posts, counts_by_sub_after_filter)."""
    from reddit_consensus.scrape import merge_posts

    nfl_only_for = nfl_only_for or {s for s in subreddits if s.lower() != "nflbets"}
    counts: dict[str, int] = {}
    groups: list[list[Any]] = []
    for sub in subreddits:
        chunk = fetch_arctic_shift_posts(
            start=start,
            end=end,
            subreddit=sub,
            nfl_only=sub.lower() in {x.lower() for x in nfl_only_for},
        )
        counts[sub] = len(chunk)
        groups.append(chunk)
    merged = merge_posts(*groups)
    # merge_posts sorts newest-first; season backtests prefer chronological
    merged = sorted(merged, key=lambda p: p.created_utc)
    return merged, counts


def nfl_season_2025_bounds() -> tuple[date, date]:
    """2025 NFL season calendar span (Week 1 through Super Bowl)."""
    return date(2025, 9, 4), date(2026, 2, 10)
