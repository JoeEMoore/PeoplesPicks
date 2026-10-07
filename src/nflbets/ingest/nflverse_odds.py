from __future__ import annotations

import logging
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo
from functools import lru_cache
from typing import Any

import httpx
import pandas as pd

from nflbets.ingest.polymarket import normalize_team

logger = logging.getLogger(__name__)

GAMES_CSV = "https://raw.githubusercontent.com/nflverse/nfldata/master/data/games.csv"

# ESPN / other feeds often use LAR; nflverse Lee Sharpe file uses LA.
_TO_NFLVERSE = {"LAR": "LA"}
_FROM_NFLVERSE = {"LA": "LAR"}


def to_nflverse_team(abbr: str | None) -> str | None:
    if not abbr:
        return None
    t = normalize_team(abbr) or abbr.upper()
    return _TO_NFLVERSE.get(t, t)


def from_nflverse_team(abbr: str | None) -> str | None:
    if not abbr:
        return None
    t = str(abbr).upper()
    return _FROM_NFLVERSE.get(t, t)


@lru_cache(maxsize=4)
def load_games_csv(*, seasons: tuple[int, ...] | None = None) -> pd.DataFrame:
    """Load nflverse games (schedules + odds + results)."""
    df = pd.read_csv(GAMES_CSV)
    if seasons:
        df = df[df["season"].isin(list(seasons))]
    return df


def games_as_records(
    *,
    season: int | None = None,
    seasons: tuple[int, ...] | None = None,
    game_types: tuple[str, ...] = ("REG", "POST"),
) -> list[dict[str, Any]]:
    """Finished games as dicts compatible with reddit backtest loop."""
    if season is not None:
        seasons = (season,)
    df = load_games_csv(seasons=seasons)
    if game_types:
        df = df[df["game_type"].isin(list(game_types))]
    df = df[df["home_score"].notna() & df["away_score"].notna()]
    out: list[dict[str, Any]] = []
    for row in df.itertuples(index=False):
        r = row._asdict() if hasattr(row, "_asdict") else dict(zip(df.columns, row))
        home = from_nflverse_team(str(r.get("home_team") or ""))
        away = from_nflverse_team(str(r.get("away_team") or ""))
        if not home or not away:
            continue
        kickoff = None
        gd = r.get("gameday")
        gt = r.get("gametime")
        if pd.notna(gd):
            time_part = str(gt) if pd.notna(gt) and str(gt) not in {"nan", ""} else "13:00"
            try:
                local = datetime.strptime(f"{gd} {time_part}", "%Y-%m-%d %H:%M").replace(
                    tzinfo=ZoneInfo("America/New_York")
                )
                kickoff = local.astimezone(timezone.utc).isoformat()
            except ValueError:
                kickoff = str(gd)
        out.append(
            {
                "game_id": str(r.get("game_id") or ""),
                "kickoff": kickoff,
                "gameday": str(gd) if pd.notna(gd) else None,
                "home_team": home,
                "away_team": away,
                "home_score": int(r["home_score"]),
                "away_score": int(r["away_score"]),
                "status": "STATUS_FINAL",
                "nflverse": r,
            }
        )
    return sorted(out, key=lambda g: g.get("kickoff") or g.get("gameday") or "")


def build_odds_index(df: pd.DataFrame | None = None) -> dict[tuple[str, str, str], dict[str, Any]]:
    """Index by (gameday, away, home) in nflverse team codes."""
    if df is None:
        df = load_games_csv()
    idx: dict[tuple[str, str, str], dict[str, Any]] = {}
    for row in df.itertuples(index=False):
        r = row._asdict() if hasattr(row, "_asdict") else dict(zip(df.columns, row))
        gd = r.get("gameday")
        if pd.isna(gd):
            continue
        away = str(r.get("away_team") or "").upper()
        home = str(r.get("home_team") or "").upper()
        idx[(str(gd), away, home)] = r
    return idx


def lookup_game(
    *,
    away: str,
    home: str,
    gameday: str | None,
    kickoff_iso: str | None,
    index: dict[tuple[str, str, str], dict[str, Any]] | None = None,
) -> dict[str, Any] | None:
    if index is None:
        index = build_odds_index()
    a = to_nflverse_team(away)
    h = to_nflverse_team(home)
    if not a or not h:
        return None
    day = gameday
    if not day and kickoff_iso:
        day = kickoff_iso[:10]
    if not day:
        return None
    hit = index.get((day, a, h))
    if hit:
        return hit
    # kickoff UTC vs US gameday mismatch: try ±1 calendar day
    try:
        d = date.fromisoformat(day[:10])
        for delta in (-1, 1):
            alt = (d.fromordinal(d.toordinal() + delta)).isoformat()
            hit = index.get((alt, a, h))
            if hit:
                return hit
    except ValueError:
        pass
    return None


def american_profit(*, stake: float, odds: float | int | None, won: bool) -> float | None:
    if odds is None or (isinstance(odds, float) and pd.isna(odds)):
        return None
    o = float(odds)
    if not won:
        return -stake
    if o > 0:
        return stake * (o / 100.0)
    if o < 0:
        return stake * (100.0 / abs(o))
    return None


def moneyline_winner(home_score: int, away_score: int, *, home: str, away: str) -> str | None:
    if home_score > away_score:
        return home
    if away_score > home_score:
        return away
    return None


def spread_result(
    *,
    home_score: int,
    away_score: int,
    pick_team: str,
    home: str,
    away: str,
    pick_line: float,
) -> bool | None:
    """
    Grade spread using the extracted Reddit line (team-relative, e.g. CLE +12.5).

    Push returns None (caller should set pnl=0).
    """
    if pick_team == home:
        margin = home_score - away_score
    elif pick_team == away:
        margin = away_score - home_score
    else:
        return None
    adj = margin + pick_line
    if adj > 0:
        return True
    if adj < 0:
        return False
    return None


def settle_pick_nflverse(
    row: dict[str, Any],
    *,
    pick_team: str,
    pick_kind: str,
    pick_line: float | None,
    home: str,
    away: str,
    stake: float,
) -> tuple[bool | None, float | None, int | float | None, str]:
    """
    Returns (won, pnl, american_odds, entry_source).

    won: True/False, None for push or undecided
    """
    hs = int(row["home_score"])
    as_ = int(row["away_score"])
    winner = moneyline_winner(hs, as_, home=home, away=away)

    if pick_kind == "spread":
        if pick_line is None:
            return None, None, None, "nflverse:missing_line"
        covered = spread_result(
            home_score=hs,
            away_score=as_,
            pick_team=pick_team,
            home=home,
            away=away,
            pick_line=pick_line,
        )
        if covered is None:
            return None, 0.0, None, "nflverse:spread_push"
        odds = row.get("home_spread_odds") if pick_team == home else row.get("away_spread_odds")
        pnl = american_profit(stake=stake, odds=odds, won=covered)
        src = f"nflverse:spread@{odds}"
        return covered, pnl, odds, src

    # ml and team_mention → moneyline
    won = pick_team == winner if winner else None
    if won is None:
        return None, None, None, "nflverse:ml_push"
    odds = row.get("home_moneyline") if pick_team == home else row.get("away_moneyline")
    pnl = american_profit(stake=stake, odds=odds, won=won)
    return won, pnl, odds, f"nflverse:ml@{odds}"


def ping_nflverse() -> dict[str, Any]:
    try:
        with httpx.Client(timeout=30.0, follow_redirects=True) as client:
            resp = client.head(GAMES_CSV)
            ok = resp.status_code < 400
        df = load_games_csv(seasons=(2025,))
        n = len(df)
        return {"ok": ok, "season_2025_rows": n}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc)}
