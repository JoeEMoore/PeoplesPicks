"""Keep NFL-relevant posts from multi-sport subs (e.g. r/sportsbook)."""

from __future__ import annotations

import re
from typing import Any

from reddit_consensus.extract import ABBRS, ALIAS_PATTERN, TEAM_ALIASES, extract_picks

# Sport / league noise — strong reject unless overridden by clear NFL signal.
_OTHER_SPORT = re.compile(
    r"\b(?:"
    r"nba|mlb|nhl|mls|ufc|mma|wnba|pga|atp|wta|"
    r"premier\s+league|epl|la\s+liga|bundesliga|serie\s+a|"
    r"ncaab|ncaaf|cfb|cbb|college\s+football|march\s+madness|"
    r"world\s+series|stanley\s+cup|"
    r"soccer|tennis|golf|boxing|cricket|f1|formula\s*1|"
    r"nhl\s+picks|nba\s+picks|mlb\s+picks|ncaaf\s+picks|cfb\s+picks"
    r")\b",
    re.I,
)

_NFL_CONTEXT = re.compile(
    r"\b(?:"
    r"nfl|super\s*bowl|touchdown|quarterback|\bqb\b|"
    r"nflbets|thursday\s+night|"
    r"sunday\s+night|monday\s+night|\btnf\b|\bsnf\b|\bmnf\b|"
    r"redzone|fantasy\s+football"
    r")\b",
    re.I,
)

# Nicknames that are uniquely (or strongly) NFL vs other leagues.
_NFL_UNIQUE = re.compile(
    r"\b(?:"
    r"packers|chiefs|bills|bengals|browns|steelers|ravens|patriots|"
    r"dolphins|jets|eagles|commanders|cowboys|"
    r"bears|lions|vikings|falcons|saints|panthers|buccaneers|bucs|"
    r"rams|49ers|niners|seahawks|raiders|chargers|broncos|"
    r"texans|colts|jaguars|titans|football\s+team"
    r")\b",
    re.I,
)

_NFL_ABBR_RE = re.compile(
    r"\b(" + "|".join(sorted(ABBRS, key=len, reverse=True)) + r")\b"
)


def _blob(title: str, selftext: str = "") -> str:
    return f"{title or ''}\n{selftext or ''}"


def nfl_signal_score(title: str, selftext: str = "") -> int:
    """
    Higher = more likely NFL betting content.
    Used for filtering multi-sport subs; not a quality score for picks.
    """
    text = _blob(title, selftext)
    if not text.strip():
        return 0
    score = 0
    lower = text.lower()

    if _NFL_CONTEXT.search(text):
        score += 3
    if _NFL_UNIQUE.search(text):
        score += 3

    # Distinct NFL teams mentioned (alias or abbr)
    teams: set[str] = set()
    for m in ALIAS_PATTERN.finditer(text):
        t = TEAM_ALIASES.get(m.group(1).lower())
        if t:
            teams.add(t)
    for m in _NFL_ABBR_RE.finditer(text):
        teams.add(m.group(1).upper())
    score += min(len(teams), 3)

    # Structured picks that normalize to NFL teams
    for pk in extract_picks(text):
        if pk.kind in {"spread", "ml", "team_mention"}:
            parts = pk.key.split(":")
            if len(parts) >= 2 and parts[1].upper() in ABBRS:
                score += 2
                break
        if pk.kind == "matchup":
            score += 2
            break

    if _OTHER_SPORT.search(text):
        # Multi-sport card: keep only if NFL signal is already strong
        score -= 4
        # Common "NFL / NBA card" titles — don't zero out entirely
        if "nfl" in lower:
            score += 2

    return score


def is_nfl_post(title: str, selftext: str = "", *, min_score: int = 3) -> bool:
    """Return True if the post looks like NFL (or NFL-section) betting talk."""
    return nfl_signal_score(title, selftext) >= min_score


def filter_nfl_posts(posts: list[Any], *, min_score: int = 3) -> list[Any]:
    kept: list[Any] = []
    for post in posts:
        title = getattr(post, "title", "") or ""
        selftext = getattr(post, "selftext", "") or ""
        if is_nfl_post(title, selftext, min_score=min_score):
            kept.append(post)
    return kept
