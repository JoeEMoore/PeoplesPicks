from __future__ import annotations

import json
import math
import re
from datetime import datetime, timezone
from typing import Any

from nflbets.config import Settings, get_settings
from nflbets.db import get_connection
from nflbets.ingest.nfl_stats import seed_default_elos, sync_games_from_espn

MODEL_VERSION = "elo-v1"
HOME_ADVANTAGE = 55.0  # Elo points
K_FACTOR = 20.0


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def expected_score(elo_a: float, elo_b: float) -> float:
    return 1.0 / (1.0 + 10 ** ((elo_b - elo_a) / 400.0))


def get_elo(conn, team: str) -> float:
    row = conn.execute("SELECT elo FROM team_ratings WHERE team=?", (team,)).fetchone()
    return float(row["elo"]) if row else 1500.0


def update_elo(conn, winner: str, loser: str, tie: bool = False) -> None:
    now = utc_now()
    ew = get_elo(conn, winner)
    el = get_elo(conn, loser)
    if tie:
        exp_w = expected_score(ew, el)
        exp_l = 1 - exp_w
        new_w = ew + K_FACTOR * (0.5 - exp_w)
        new_l = el + K_FACTOR * (0.5 - exp_l)
    else:
        exp_w = expected_score(ew, el)
        new_w = ew + K_FACTOR * (1 - exp_w)
        new_l = el + K_FACTOR * (0 - (1 - exp_w))
    for team, rating in ((winner, new_w), (loser, new_l)):
        conn.execute(
            """
            INSERT INTO team_ratings (team, elo, games_played, updated_at)
            VALUES (?, ?, 1, ?)
            ON CONFLICT(team) DO UPDATE SET
                elo=excluded.elo,
                games_played=team_ratings.games_played + 1,
                updated_at=excluded.updated_at
            """,
            (team, rating, now),
        )


def rebuild_elos_from_finals(settings: Settings | None = None) -> int:
    """Reset ratings then walk final games chronologically."""
    settings = settings or get_settings()
    seed_default_elos(settings)
    with get_connection(settings) as conn:
        conn.execute("UPDATE team_ratings SET elo=1500.0, games_played=0, updated_at=?", (utc_now(),))
        rows = conn.execute(
            """
            SELECT home_team, away_team, home_score, away_score
            FROM games
            WHERE status IN ('STATUS_FINAL', 'STATUS_FINAL_OVERTIME')
              AND home_score IS NOT NULL AND away_score IS NOT NULL
            ORDER BY kickoff ASC
            """
        ).fetchall()
        for g in rows:
            if g["home_score"] > g["away_score"]:
                update_elo(conn, g["home_team"], g["away_team"])
            elif g["away_score"] > g["home_score"]:
                update_elo(conn, g["away_team"], g["home_team"])
            else:
                update_elo(conn, g["home_team"], g["away_team"], tie=True)
        return len(rows)


def predict_home_win_prob(home: str, away: str, settings: Settings | None = None) -> dict[str, Any]:
    settings = settings or get_settings()
    seed_default_elos(settings)
    with get_connection(settings) as conn:
        home_elo = get_elo(conn, home)
        away_elo = get_elo(conn, away)
    adj_home = home_elo + HOME_ADVANTAGE
    p_home = expected_score(adj_home, away_elo)
    features = {
        "home_elo": home_elo,
        "away_elo": away_elo,
        "home_advantage": HOME_ADVANTAGE,
        "adj_home_elo": adj_home,
    }
    return {
        "home_team": home,
        "away_team": away,
        "p_home": p_home,
        "p_away": 1 - p_home,
        "features": features,
        "model_version": MODEL_VERSION,
    }


def persist_prediction(
    pred: dict[str, Any],
    *,
    game_id: str | None = None,
    condition_id: str | None = None,
    settings: Settings | None = None,
) -> int:
    settings = settings or get_settings()
    with get_connection(settings) as conn:
        cur = conn.execute(
            """
            INSERT INTO model_predictions (
                game_id, condition_id, home_team, away_team,
                p_home, features_json, model_version, as_of
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                game_id,
                condition_id,
                pred["home_team"],
                pred["away_team"],
                pred["p_home"],
                json.dumps(pred["features"]),
                pred["model_version"],
                utc_now(),
            ),
        )
        return int(cur.lastrowid)


def predict_for_markets(settings: Settings | None = None) -> list[dict[str, Any]]:
    settings = settings or get_settings()
    sync_games_from_espn(settings)
    seed_default_elos(settings)
    out: list[dict[str, Any]] = []
    with get_connection(settings) as conn:
        markets = conn.execute(
            """
            SELECT condition_id, home_team, away_team, question
            FROM markets
            WHERE active=1 AND closed=0 AND home_team IS NOT NULL AND away_team IS NOT NULL
            """
        ).fetchall()
    for m in markets:
        # Ambiguous vs ordering: assume stored home/away; for moneyline YES often = first team.
        pred = predict_home_win_prob(m["home_team"], m["away_team"], settings)
        pid = persist_prediction(pred, condition_id=m["condition_id"], settings=settings)
        out.append({**pred, "condition_id": m["condition_id"], "prediction_id": pid})
    return out


def logistic(x: float) -> float:
    return 1.0 / (1.0 + math.exp(-x))


def parse_team_from_question_for_yes(question: str, home: str | None, away: str | None) -> str | None:
    """Infer which team YES refers to when question is 'Will X win?' style."""
    q = (question or "").lower()
    if home and home.lower() in q and (not away or away.lower() not in q.split("vs")[0] if "vs" in q else True):
        # crude: if only home mentioned early
        pass
    m = re.search(r"will (?:the )?(.+?) (?:win|beat)", q, re.I)
    if m:
        from nflbets.ingest.polymarket import normalize_team

        return normalize_team(m.group(1))
    return home
