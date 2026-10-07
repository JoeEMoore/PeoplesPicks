from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any

import httpx

from nflbets.config import Settings, get_settings
from nflbets.db import get_connection
from nflbets.ingest.polymarket import normalize_team

logger = logging.getLogger(__name__)

# ESPN public scoreboard — no API key required for personal tooling.
ESPN_SCOREBOARD = "https://site.api.espn.com/apis/site/v2/sports/football/nfl/scoreboard"
ESPN_TEAMS = "https://site.api.espn.com/apis/site/v2/sports/football/nfl/teams"


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def fetch_scoreboard(dates: str | None = None) -> dict[str, Any]:
    params = {}
    if dates:
        params["dates"] = dates
    with httpx.Client(timeout=30.0) as client:
        resp = client.get(ESPN_SCOREBOARD, params=params or None)
        resp.raise_for_status()
        return resp.json()


def _events_to_game_rows(payload: dict[str, Any]) -> list[dict[str, Any]]:
    season = (payload.get("season") or {}).get("year")
    week = (payload.get("week") or {}).get("number")
    rows: list[dict[str, Any]] = []
    for event in payload.get("events") or []:
        game_id = str(event.get("id"))
        comp = (event.get("competitions") or [{}])[0]
        competitors = comp.get("competitors") or []
        home = away = None
        home_score = away_score = None
        for c in competitors:
            team = c.get("team") or {}
            abbr = normalize_team(team.get("abbreviation") or team.get("displayName"))
            score = c.get("score")
            try:
                score_i = int(score) if score is not None and str(score) != "" else None
            except ValueError:
                score_i = None
            if c.get("homeAway") == "home":
                home, home_score = abbr, score_i
            else:
                away, away_score = abbr, score_i
        if not home or not away:
            continue
        status = ((event.get("status") or {}).get("type") or {}).get("name")
        rows.append(
            {
                "game_id": game_id,
                "season": season,
                "week": week,
                "home_team": home,
                "away_team": away,
                "home_score": home_score,
                "away_score": away_score,
                "kickoff": event.get("date"),
                "status": status,
                "raw_json": event,
            }
        )
    return rows


def fetch_games_range(*, days: int = 14) -> list[dict[str, Any]]:
    """Walk ESPN daily scoreboards for the last N days (plus today)."""
    from datetime import timedelta

    by_id: dict[str, dict[str, Any]] = {}
    today = datetime.now(timezone.utc).date()
    for offset in range(0, max(days, 0) + 1):
        day = today - timedelta(days=offset)
        stamp = day.strftime("%Y%m%d")
        try:
            payload = fetch_scoreboard(stamp)
        except Exception as exc:  # noqa: BLE001
            logger.warning("ESPN scoreboard %s failed: %s", stamp, exc)
            continue
        for row in _events_to_game_rows(payload):
            by_id[row["game_id"]] = row
    # Also include current week board (sometimes dates= misses multi-day slates)
    try:
        for row in _events_to_game_rows(fetch_scoreboard()):
            by_id[row["game_id"]] = row
    except Exception as exc:  # noqa: BLE001
        logger.warning("ESPN current scoreboard failed: %s", exc)
    return sorted(by_id.values(), key=lambda g: g.get("kickoff") or "")


def sync_games_from_espn(settings: Settings | None = None, *, days: int | None = None) -> int:
    settings = settings or get_settings()
    if days is not None:
        games = fetch_games_range(days=days)
    else:
        games = _events_to_game_rows(fetch_scoreboard())
    now = utc_now()
    count = 0
    with get_connection(settings) as conn:
        for g in games:
            conn.execute(
                """
                INSERT INTO games (
                    game_id, season, week, home_team, away_team,
                    home_score, away_score, kickoff, status, raw_json, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(game_id) DO UPDATE SET
                    home_score=excluded.home_score,
                    away_score=excluded.away_score,
                    status=excluded.status,
                    raw_json=excluded.raw_json,
                    updated_at=excluded.updated_at
                """,
                (
                    g["game_id"],
                    g.get("season"),
                    g.get("week"),
                    g["home_team"],
                    g["away_team"],
                    g.get("home_score"),
                    g.get("away_score"),
                    g.get("kickoff"),
                    g.get("status"),
                    json.dumps(g.get("raw_json") or {}),
                    now,
                ),
            )
            count += 1
    return count


def list_upcoming_games(settings: Settings | None = None) -> list[dict[str, Any]]:
    settings = settings or get_settings()
    with get_connection(settings) as conn:
        rows = conn.execute(
            """
            SELECT * FROM games
            WHERE status IS NULL OR status NOT IN ('STATUS_FINAL', 'STATUS_FINAL_OVERTIME')
            ORDER BY kickoff
            """
        ).fetchall()
        return [dict(r) for r in rows]


def seed_default_elos(settings: Settings | None = None) -> int:
    """Seed league-average Elo for all 32 teams if missing."""
    settings = settings or get_settings()
    teams = [
        "ARI", "ATL", "BAL", "BUF", "CAR", "CHI", "CIN", "CLE", "DAL", "DEN",
        "DET", "GB", "HOU", "IND", "JAX", "KC", "LV", "LAC", "LAR", "MIA",
        "MIN", "NE", "NO", "NYG", "NYJ", "PHI", "PIT", "SF", "SEA", "TB",
        "TEN", "WAS",
    ]
    now = utc_now()
    n = 0
    with get_connection(settings) as conn:
        for team in teams:
            cur = conn.execute("SELECT 1 FROM team_ratings WHERE team=?", (team,)).fetchone()
            if cur:
                continue
            conn.execute(
                "INSERT INTO team_ratings (team, elo, games_played, updated_at) VALUES (?, ?, 0, ?)",
                (team, 1500.0, now),
            )
            n += 1
    return n
