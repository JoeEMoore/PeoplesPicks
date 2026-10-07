from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from nflbets.config import Settings, get_settings
from nflbets.db import get_connection
from nflbets.model.fair_odds import predict_home_win_prob


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class TradeSuggestion:
    condition_id: str
    question: str
    token_id: str
    side: str
    entry_ask: float
    fair_prob: float
    edge: float
    target_sell: float
    stop_price: float
    time_stop: str
    size_cap_usd: float
    rationale: str
    home_team: str | None = None
    away_team: str | None = None
    sentiment_score: float | None = None
    sentiment_action: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _latest_yes_snapshot(conn, condition_id: str) -> dict[str, Any] | None:
    row = conn.execute(
        """
        SELECT * FROM snapshots
        WHERE condition_id=? AND side='YES'
        ORDER BY captured_at DESC LIMIT 1
        """,
        (condition_id,),
    ).fetchone()
    return dict(row) if row else None


def compute_exits(
    *,
    fair_prob: float,
    entry_ask: float,
    game_start: str | None,
    settings: Settings,
) -> tuple[float, float, str]:
    # Capture part of edge toward fair value; stop if edge gone / adverse move.
    target = min(0.99, max(entry_ask + 0.02, fair_prob - 0.01))
    stop = max(0.01, entry_ask - max(0.05, (fair_prob - entry_ask)))
    if game_start:
        try:
            kick = datetime.fromisoformat(game_start.replace("Z", "+00:00"))
            time_stop_dt = kick - timedelta(hours=settings.time_stop_hours_before_kickoff)
        except ValueError:
            time_stop_dt = utc_now() + timedelta(days=2)
    else:
        time_stop_dt = utc_now() + timedelta(days=2)
    return target, stop, time_stop_dt.isoformat()


def scan_edges(
    settings: Settings | None = None,
    *,
    apply_sentiment: bool = True,
) -> list[TradeSuggestion]:
    settings = settings or get_settings()
    suggestions: list[TradeSuggestion] = []
    with get_connection(settings) as conn:
        markets = conn.execute(
            """
            SELECT * FROM markets
            WHERE active=1 AND closed=0
            ORDER BY game_start_time IS NULL, game_start_time
            """
        ).fetchall()
        for m in markets:
            if not m["home_team"] or not m["away_team"] or not m["yes_token_id"]:
                continue
            snap = _latest_yes_snapshot(conn, m["condition_id"])
            if not snap or snap["best_ask"] is None:
                continue
            ask = float(snap["best_ask"])
            bid = float(snap["best_bid"]) if snap["best_bid"] is not None else None
            ask_depth = float(snap["ask_depth"] or 0)
            # Rough liquidity proxy in shares * price
            liquidity = ask_depth * ask
            if liquidity < settings.min_liquidity_usd and ask_depth < settings.min_liquidity_usd:
                continue

            pred = predict_home_win_prob(m["home_team"], m["away_team"], settings)
            # YES token maps to home win for our stored matchup convention.
            p_yes = pred["p_home"]
            p_no = 1 - p_yes

            candidates: list[tuple[str, str, float, float]] = []
            # side, token, fair, ask
            candidates.append(("YES", m["yes_token_id"], p_yes, ask))
            if m["no_token_id"]:
                # NO ask ≈ 1 - YES bid when NO book missing; prefer NO snapshot if present
                no_snap = conn.execute(
                    """
                    SELECT best_ask FROM snapshots
                    WHERE condition_id=? AND side='NO'
                    ORDER BY captured_at DESC LIMIT 1
                    """,
                    (m["condition_id"],),
                ).fetchone()
                no_ask = float(no_snap["best_ask"]) if no_snap and no_snap["best_ask"] is not None else (
                    (1 - bid) if bid is not None else None
                )
                if no_ask is not None:
                    candidates.append(("NO", m["no_token_id"], p_no, no_ask))

            for side, token_id, fair, entry in candidates:
                edge = fair - entry - settings.fee_buffer
                if edge < settings.min_edge:
                    continue
                target, stop, time_stop = compute_exits(
                    fair_prob=fair,
                    entry_ask=entry,
                    game_start=m["game_start_time"],
                    settings=settings,
                )
                rationale = (
                    f"Elo fair={fair:.3f} vs ask={entry:.3f}; "
                    f"edge={edge:.3f} after fee buffer {settings.fee_buffer:.3f}. "
                    f"{m['away_team']} @ {m['home_team']}."
                )
                suggestions.append(
                    TradeSuggestion(
                        condition_id=m["condition_id"],
                        question=m["question"] or "",
                        token_id=token_id,
                        side=side,
                        entry_ask=entry,
                        fair_prob=fair,
                        edge=edge,
                        target_sell=target,
                        stop_price=stop,
                        time_stop=time_stop,
                        size_cap_usd=settings.max_position_usd,
                        rationale=rationale,
                        home_team=m["home_team"],
                        away_team=m["away_team"],
                    )
                )

    suggestions.sort(key=lambda s: s.edge, reverse=True)

    if apply_sentiment and settings.twitter_enabled:
        from nflbets.ingest.twitter import score_matchup_sentiment

        filtered: list[TradeSuggestion] = []
        for s in suggestions:
            sent = score_matchup_sentiment(s.home_team or "", s.away_team or "", settings=settings)
            s.sentiment_score = sent.get("skew")
            s.sentiment_action = sent.get("action")
            if sent.get("action") == "veto":
                s.rationale += " | Twitter veto: conflicting/breaking narrative."
                continue
            if sent.get("action") == "boost":
                s.rationale += f" | Twitter boost skew={sent.get('skew'):.2f}."
            filtered.append(s)
        suggestions = filtered

    return suggestions


def persist_signals(suggestions: list[TradeSuggestion], settings: Settings | None = None) -> int:
    settings = settings or get_settings()
    now = utc_now().isoformat()
    n = 0
    with get_connection(settings) as conn:
        for s in suggestions:
            conn.execute(
                """
                INSERT INTO signals (
                    condition_id, token_id, side, entry_ask, fair_prob, edge,
                    target_sell, stop_price, time_stop, size_cap_usd, rationale,
                    sentiment_score, sentiment_action, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    s.condition_id,
                    s.token_id,
                    s.side,
                    s.entry_ask,
                    s.fair_prob,
                    s.edge,
                    s.target_sell,
                    s.stop_price,
                    s.time_stop,
                    s.size_cap_usd,
                    s.rationale,
                    s.sentiment_score,
                    s.sentiment_action,
                    now,
                ),
            )
            n += 1
    return n
