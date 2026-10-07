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
) -> list[Any]:
    """
    Historical r/nflbets submissions via Arctic Shift.

    Walks weekly chunks; paginates each chunk with `before=` (API returns newest-first).
    Returns RedditPost-like objects from reddit_consensus.scrape when available.
    """
    from reddit_consensus.scrape import RedditPost, _normalize_submission  # local package

    headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    by_id: dict[str, RedditPost] = {}
    chunk_start = start

    with httpx.Client(timeout=60.0, headers=headers) as client:
        while chunk_start <= end:
            chunk_end = min(chunk_start + timedelta(days=chunk_days - 1), end)
            after_bound = chunk_start.isoformat()
            before_bound: str | int = (chunk_end + timedelta(days=1)).isoformat()
            pages = 0
            while pages < 80:
                pages += 1
                params = {
                    "subreddit": subreddit,
                    "after": after_bound,
                    "before": before_bound,
                    "limit": limit,
                }
                try:
                    resp = client.get(ARCTIC_POSTS, params=params)
                except Exception as exc:  # noqa: BLE001
                    logger.warning("Arctic Shift error %s–%s: %s", chunk_start, chunk_end, exc)
                    break
                if resp.status_code == 429:
                    logger.warning("Arctic Shift 429; sleeping 25s")
                    time.sleep(25)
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
                    "Arctic %s→%s page %s: +%s (total %s)",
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
                time.sleep(0.5)
            chunk_start = chunk_end + timedelta(days=1)
            time.sleep(0.35)

    posts = sorted(by_id.values(), key=lambda p: p.created_utc)
    logger.info("Arctic Shift collected %s posts %s → %s", len(posts), start, end)
    return posts


def nfl_season_2025_bounds() -> tuple[date, date]:
    """2025 NFL season calendar span (Week 1 through Super Bowl)."""
    return date(2025, 9, 4), date(2026, 2, 10)
