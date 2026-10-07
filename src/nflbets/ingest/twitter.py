from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone
from typing import Any

import httpx

from nflbets.config import Settings, get_settings
from nflbets.db import get_connection

logger = logging.getLogger(__name__)

POS_WORDS = {
    "win", "wins", "winning", "cover", "covers", "lock", "locks", "smash",
    "easy", "dominant", "great", "best", "undervalued", "value",
}
NEG_WORDS = {
    "lose", "loses", "losing", "dog", "fade", "trash", "injured", "injury",
    "out", "questionable", "blowout", "overrated", "avoid", "terrible",
}
VETO_WORDS = {
    "ruled out", "season ending", "ir", "emergency", "breaking:", "scratch",
}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _tokenize(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9']+", text.lower()))


def score_texts(texts: list[str]) -> dict[str, Any]:
    pos = neg = neu = 0
    for t in texts:
        tokens = _tokenize(t)
        p = len(tokens & POS_WORDS)
        n = len(tokens & NEG_WORDS)
        if p > n:
            pos += 1
        elif n > p:
            neg += 1
        else:
            neu += 1
    total = max(pos + neg + neu, 1)
    skew = (pos - neg) / total
    action = "neutral"
    joined = " ".join(texts).lower()
    if any(v in joined for v in VETO_WORDS):
        action = "veto"
    elif skew >= 0.25:
        action = "boost"
    elif skew <= -0.25:
        action = "veto"
    return {
        "pos_count": pos,
        "neg_count": neg,
        "neu_count": neu,
        "skew": skew,
        "action": action,
    }


def fetch_recent_tweets(query: str, settings: Settings, max_results: int = 20) -> list[str]:
    """Fetch recent tweets via X API v2 if bearer token configured."""
    if not settings.twitter_bearer_token:
        return []
    headers = {"Authorization": f"Bearer {settings.twitter_bearer_token}"}
    params = {
        "query": f"({query}) lang:en -is:retweet",
        "max_results": max(10, min(max_results, 100)),
        "tweet.fields": "created_at,lang",
    }
    with httpx.Client(timeout=30.0) as client:
        resp = client.get(
            "https://api.twitter.com/2/tweets/search/recent",
            headers=headers,
            params=params,
        )
        if resp.status_code >= 400:
            logger.warning("Twitter API error %s: %s", resp.status_code, resp.text[:200])
            return []
        data = resp.json()
        return [t.get("text", "") for t in data.get("data") or []]


def score_matchup_sentiment(
    home: str,
    away: str,
    *,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """
    Secondary filter only. Never opens trades by itself.

    If Twitter disabled or unavailable, returns neutral (no effect).
    """
    settings = settings or get_settings()
    if not settings.twitter_enabled:
        return {"skew": 0.0, "action": "neutral", "source": "disabled"}

    query = f"NFL {home} {away}"
    texts = fetch_recent_tweets(query, settings)
    if not texts:
        # Deterministic offline stub for development without API keys
        texts = [
            f"{home} look solid against {away}",
            f"Not sure about {away} this week",
        ]
        scored = score_texts(texts)
        scored["source"] = "stub"
    else:
        scored = score_texts(texts)
        scored["source"] = "twitter"

    with get_connection(settings) as conn:
        conn.execute(
            """
            INSERT INTO twitter_snapshots (
                query, home_team, away_team, pos_count, neg_count, neu_count,
                skew, sample_json, captured_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                query,
                home,
                away,
                scored["pos_count"],
                scored["neg_count"],
                scored["neu_count"],
                scored["skew"],
                json.dumps(texts[:10]),
                utc_now(),
            ),
        )
    scored["action"] = scored.get("action", "neutral")
    return scored
