"""Sentiment-aware Reddit spread scoring (endorse / negate windows)."""

from __future__ import annotations

import math
import re
from collections import defaultdict
from dataclasses import dataclass
from typing import Any

from reddit_consensus.extract import SPREAD_PATTERN, normalize_team

# Local cue words near a spread mention.
ENDORSE_RE = re.compile(
    r"\b(?:"
    r"lock|locks|locked|lean|leans|leaning|"
    r"taking|take|takes|took|"
    r"hammer|hammers|hammering|smash|smashing|"
    r"ride|riding|bang|love|loving|"
    r"feel\s+good|confident|"
    r"pick|picks|bet|bets|betting|play|plays|"
    r"backing|back|ats|side|"
    r"going\s+with|best\s+bet|my\s+pick"
    r")\b",
    re.I,
)
# Whole short title that is basically just the spread → implicit endorse on r/nflbets.
TITLE_SPREAD_ONLY = re.compile(
    r"^\s*(?:[A-Z]{2,4}|[A-Za-z .']{3,20})\s*[+-]\d+(?:\.\d+)?\s*"
    r"(?:(?:ATS|spread)\s*)?$",
    re.I,
)
NEGATE_RE = re.compile(
    r"(?:"
    r"\b(?:fade|fades|fading|faded|avoid|avoiding|avoids|"
    r"trap|trappy|trash|hate|hating|against|pass|passing)\b|"
    r"stay\s+(?:away|off)|"
    r"pass\s+on|"
    r"don'?t\s+(?:like|take|touch)|"
    r"do\s+not\s+(?:like|take|touch)|"
    r"not\s+taking"
    r")",
    re.I,
)

WINDOW = 100  # chars on each side of the spread match


@dataclass
class SentimentSpreadRow:
    key: str
    kind: str
    label: str
    mentions: int  # endorse hits (for threshold / ranking)
    weighted_score: float  # net: +endorse weights, −negate weights
    endorse_hits: int
    negate_hits: int
    post_hits: int
    comment_hits: int
    example_posts: list[str]


def _engagement_weight(score: int, num_comments: int = 0) -> float:
    return 1.0 + math.log1p(max(score, 0)) + 0.5 * math.log1p(max(num_comments, 0))


def _nearest_match_distance(regex: re.Pattern[str], text: str, center: int) -> float | None:
    best: float | None = None
    for m in regex.finditer(text):
        mid = (m.start() + m.end()) / 2
        dist = abs(mid - center)
        if best is None or dist < best:
            best = dist
    return best


def polarity_for_span(text: str, start: int, end: int, *, window: int = WINDOW) -> str:
    """
    Classify a spread mention using the nearest endorse/negate cue in a local window.

    Returns: endorse | negate | neutral | ambiguous
    """
    lo = max(0, start - window)
    hi = min(len(text), end + window)
    chunk = text[lo:hi]
    # Remap center into chunk coordinates
    center = ((start + end) / 2) - lo

    d_end = _nearest_match_distance(ENDORSE_RE, chunk, center)
    d_neg = _nearest_match_distance(NEGATE_RE, chunk, center)

    if d_end is None and d_neg is None:
        return "neutral"
    if d_end is not None and d_neg is None:
        return "endorse"
    if d_neg is not None and d_end is None:
        return "negate"
    assert d_end is not None and d_neg is not None
    if abs(d_end - d_neg) < 8:
        return "ambiguous"
    return "endorse" if d_end < d_neg else "negate"


def _implicit_title_endorse(text: str, match_start: int, match_end: int) -> bool:
    """True when the text (usually a title) is essentially just this one spread."""
    stripped = text.strip()
    if not stripped or len(stripped) > 40:
        return False
    if not TITLE_SPREAD_ONLY.match(stripped):
        return False
    # The matched span should cover most of the title
    return (match_end - match_start) >= max(3, int(0.5 * len(stripped)))


def iter_scored_spreads(
    text: str,
    *,
    weight: float,
) -> list[tuple[str, str, float, str]]:
    """
    Yield (key, label, signed_weight, polarity) for endorse/negate spread hits.

    Neutral / ambiguous mentions are skipped (endorse-only gate), except short
    title-only spreads which count as implicit endorsements.
    Negate hits contribute negative weight (flip).
    """
    if not text or text.strip() in {"[removed]", "[deleted]"}:
        return []
    out: list[tuple[str, str, float, str]] = []
    seen: set[str] = set()
    for m in SPREAD_PATTERN.finditer(text):
        team = normalize_team(m.group("team"))
        line = m.group("line")
        if not team:
            continue
        key = f"spread:{team}:{line}"
        if key in seen:
            continue
        seen.add(key)
        polarity = polarity_for_span(text, m.start(), m.end())
        if polarity in {"neutral", "ambiguous"} and _implicit_title_endorse(
            text, m.start(), m.end()
        ):
            polarity = "endorse"
        if polarity == "endorse":
            out.append((key, f"{team} {line}", +float(weight), polarity))
        elif polarity == "negate":
            out.append((key, f"{team} {line}", -float(weight), polarity))
        # remaining neutral / ambiguous → ignore
    return out


def build_sentiment_spread_consensus(posts: list[Any]) -> list[SentimentSpreadRow]:
    """Aggregate endorse/negate-weighted spreads across posts + comments."""
    stats: dict[str, dict[str, Any]] = defaultdict(
        lambda: {
            "label": "",
            "mentions": 0,
            "weighted_score": 0.0,
            "endorse_hits": 0,
            "negate_hits": 0,
            "post_hits": 0,
            "comment_hits": 0,
            "examples": [],
        }
    )

    for post in posts:
        title = getattr(post, "title", "") or ""
        selftext = getattr(post, "selftext", "") or ""
        score = int(getattr(post, "score", 0) or 0)
        n_comments = int(getattr(post, "num_comments", 0) or 0)
        post_weight = _engagement_weight(score, n_comments)
        sources: list[tuple[str, str, float]] = [
            (f"{title}\n{selftext}".strip(), "post", post_weight),
        ]
        for comment in getattr(post, "comments", None) or []:
            body = (comment.get("body") if isinstance(comment, dict) else "") or ""
            c_score = int((comment.get("score") if isinstance(comment, dict) else 0) or 0)
            sources.append((body, "comment", _engagement_weight(c_score, 0)))

        example = title[:120]
        for text, origin, weight in sources:
            for key, label, signed, polarity in iter_scored_spreads(text, weight=weight):
                bucket = stats[key]
                bucket["label"] = label
                bucket["weighted_score"] += signed
                if polarity == "endorse":
                    bucket["mentions"] += 1
                    bucket["endorse_hits"] += 1
                else:
                    bucket["negate_hits"] += 1
                if origin == "post":
                    bucket["post_hits"] += 1
                else:
                    bucket["comment_hits"] += 1
                if example and example not in bucket["examples"] and len(bucket["examples"]) < 5:
                    bucket["examples"].append(example)

    rows = [
        SentimentSpreadRow(
            key=key,
            kind="spread",
            label=b["label"],
            mentions=int(b["mentions"]),
            weighted_score=float(b["weighted_score"]),
            endorse_hits=int(b["endorse_hits"]),
            negate_hits=int(b["negate_hits"]),
            post_hits=int(b["post_hits"]),
            comment_hits=int(b["comment_hits"]),
            example_posts=list(b["examples"]),
        )
        for key, b in stats.items()
    ]
    rows.sort(key=lambda r: (r.weighted_score, r.mentions), reverse=True)
    return rows


def filter_sentiment_rows(
    rows: list[SentimentSpreadRow],
    *,
    min_endorsements: int,
    min_weighted_score: float,
) -> list[SentimentSpreadRow]:
    """Keep spreads with enough endorse hits and net score (after negate flip)."""
    return [
        r
        for r in rows
        if r.endorse_hits >= min_endorsements and r.weighted_score >= min_weighted_score
    ]
