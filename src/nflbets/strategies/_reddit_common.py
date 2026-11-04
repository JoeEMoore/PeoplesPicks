from __future__ import annotations

from typing import Any

from nflbets.ingest.polymarket import normalize_team
from nflbets.strategies.base import StrategyPick

# Preference when ranking consensus kinds for a moneyline/spread proxy.
KIND_PRIORITY = {"ml": 0, "spread": 1, "team_mention": 2}

_TEAM_NAME_TOKENS: dict[str, set[str]] = {}
for _alias, _abbr in {
    "cardinals": "ARI", "falcons": "ATL", "ravens": "BAL", "bills": "BUF",
    "panthers": "CAR", "bears": "CHI", "bengals": "CIN", "browns": "CLE",
    "cowboys": "DAL", "broncos": "DEN", "lions": "DET", "packers": "GB",
    "texans": "HOU", "colts": "IND", "jaguars": "JAX", "chiefs": "KC",
    "raiders": "LV", "chargers": "LAC", "rams": "LAR", "dolphins": "MIA",
    "vikings": "MIN", "patriots": "NE", "saints": "NO", "giants": "NYG",
    "jets": "NYJ", "eagles": "PHI", "steelers": "PIT", "49ers": "SF",
    "seahawks": "SEA", "buccaneers": "TB", "bucs": "TB", "titans": "TEN",
    "commanders": "WAS",
}.items():
    _TEAM_NAME_TOKENS.setdefault(_abbr, set()).add(_alias)


def team_search_tokens(abbr: str) -> set[str]:
    return {abbr.lower()} | _TEAM_NAME_TOKENS.get(abbr, set())


def actionable_from_row(row: Any, *, allowed_kinds: set[str] | None = None) -> StrategyPick | None:
    kind = getattr(row, "kind", None) or (row.get("kind") if isinstance(row, dict) else None)
    key = getattr(row, "key", None) or (row.get("key") if isinstance(row, dict) else None)
    label = getattr(row, "label", None) or (row.get("label") if isinstance(row, dict) else None)
    mentions = int(
        getattr(row, "mentions", None)
        or (row.get("mentions") if isinstance(row, dict) else 0)
        or 0
    )
    weighted = float(
        getattr(row, "weighted_score", None)
        or (row.get("weighted_score") if isinstance(row, dict) else 0)
        or 0
    )
    if not kind or not key:
        return None
    if allowed_kinds is not None and kind not in allowed_kinds:
        return None
    if kind not in KIND_PRIORITY:
        return None
    parts = str(key).split(":")
    team = normalize_team(parts[1]) if len(parts) >= 2 else None
    if not team:
        return None
    line = None
    if kind == "spread" and len(parts) >= 3:
        try:
            line = float(parts[2])
        except ValueError:
            line = None
    return StrategyPick(
        pick_team=team,
        market=str(kind),
        label=str(label or key),
        line=line,
        confidence=weighted,
        meta={"key": str(key), "mentions": mentions, "weighted_score": weighted},
    )


def top_actionable(
    rows: list[Any],
    *,
    team_filter: set[str] | None = None,
    allowed_kinds: set[str] | None = None,
) -> StrategyPick | None:
    candidates: list[tuple[int, int, StrategyPick]] = []
    for idx, row in enumerate(rows):
        pick = actionable_from_row(row, allowed_kinds=allowed_kinds)
        if not pick:
            continue
        if team_filter and pick.pick_team not in team_filter:
            continue
        candidates.append((KIND_PRIORITY.get(pick.market, 9), idx, pick))
    if not candidates:
        return None
    candidates.sort(key=lambda x: (x[0], x[1]))
    return candidates[0][2]


def relevant_posts_for_game(
    posts: list[Any],
    *,
    home: str,
    away: str,
    kick_ts: float | None,
    lookback_days: int = 7,
    pre_kickoff_only: bool = True,
) -> list[Any]:
    from reddit_consensus.extract import extract_picks

    tokens = team_search_tokens(home) | team_search_tokens(away)
    lookback_start = (kick_ts - lookback_days * 86400) if kick_ts else None
    relevant: list[Any] = []
    for post in posts:
        created = getattr(post, "created_utc", None)
        if pre_kickoff_only and kick_ts and created and created > kick_ts:
            continue
        if lookback_start and created and created < lookback_start:
            continue
        title = getattr(post, "title", "") or ""
        selftext = getattr(post, "selftext", "") or ""
        blob = f"{title}\n{selftext}".lower()
        if any(tok in blob for tok in tokens):
            relevant.append(post)
            continue
        full = post.full_text() if hasattr(post, "full_text") else f"{title}\n{selftext}"
        teams: set[str] = set()
        for pk in extract_picks(full):
            parts = pk.key.split(":")
            if pk.kind in {"ml", "spread", "team_mention"} and len(parts) >= 2:
                t = normalize_team(parts[1])
                if t:
                    teams.add(t)
            if pk.kind == "matchup" and len(parts) >= 3:
                a = normalize_team(parts[1])
                b = normalize_team(parts[2])
                if a:
                    teams.add(a)
                if b:
                    teams.add(b)
        if teams & {home, away}:
            relevant.append(post)
    return relevant


def parse_kick_ts(kickoff: str | None) -> float | None:
    if not kickoff:
        return None
    from datetime import datetime

    raw = kickoff.replace("Z", "+00:00")
    try:
        return datetime.fromisoformat(raw).timestamp()
    except ValueError:
        return None
