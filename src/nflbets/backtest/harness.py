from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from nflbets.config import Settings, get_settings
from nflbets.db import get_connection
from nflbets.model.fair_odds import expected_score, HOME_ADVANTAGE


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class BacktestResult:
    trades: int
    wins: int
    losses: int
    total_pnl: float
    hit_rate: float | None
    avg_edge: float | None
    max_drawdown: float
    notes: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "trades": self.trades,
            "wins": self.wins,
            "losses": self.losses,
            "total_pnl": self.total_pnl,
            "hit_rate": self.hit_rate,
            "avg_edge": self.avg_edge,
            "max_drawdown": self.max_drawdown,
            "notes": self.notes,
        }


def _equity_drawdown(pnls: list[float]) -> float:
    equity = 0.0
    peak = 0.0
    max_dd = 0.0
    for p in pnls:
        equity += p
        peak = max(peak, equity)
        max_dd = min(max_dd, equity - peak)
    return abs(max_dd)


def run_snapshot_backtest(settings: Settings | None = None) -> BacktestResult:
    """
    Replay stored snapshots with as-of Elo features only (no future games).

    For each YES snapshot, estimate fair p* from team_ratings as stored
    (ratings should be rebuilt from finals before kickoff in production loops).
    Enter when edge >= min_edge; exit at next snapshot target/stop or last mid.
    """
    settings = settings or get_settings()
    trades_pnl: list[float] = []
    edges: list[float] = []
    wins = losses = 0

    with get_connection(settings) as conn:
        markets = {
            r["condition_id"]: dict(r)
            for r in conn.execute("SELECT * FROM markets").fetchall()
        }
        elos = {
            r["team"]: float(r["elo"])
            for r in conn.execute("SELECT team, elo FROM team_ratings").fetchall()
        }
        snaps = conn.execute(
            """
            SELECT * FROM snapshots
            WHERE side='YES' AND best_ask IS NOT NULL
            ORDER BY captured_at ASC
            """
        ).fetchall()

        open_pos: dict[str, dict[str, Any]] = {}
        for snap in snaps:
            m = markets.get(snap["condition_id"])
            if not m or not m.get("home_team") or not m.get("away_team"):
                continue
            home_elo = elos.get(m["home_team"], 1500.0)
            away_elo = elos.get(m["away_team"], 1500.0)
            fair = expected_score(home_elo + HOME_ADVANTAGE, away_elo)
            ask = float(snap["best_ask"])
            bid = float(snap["best_bid"]) if snap["best_bid"] is not None else ask
            edge = fair - ask - settings.fee_buffer
            cid = snap["condition_id"]

            # Manage open
            if cid in open_pos:
                pos = open_pos[cid]
                mark = bid
                exit_reason = None
                if mark >= pos["target"]:
                    exit_reason = "target"
                elif mark <= pos["stop"]:
                    exit_reason = "stop"
                if exit_reason:
                    pnl = (mark - pos["entry"]) * pos["shares"]
                    trades_pnl.append(pnl)
                    edges.append(pos["edge"])
                    if pnl > 0:
                        wins += 1
                    else:
                        losses += 1
                    del open_pos[cid]
                continue

            if edge >= settings.min_edge:
                entry = min(0.99, ask + settings.slippage)
                shares = settings.max_position_usd / entry
                open_pos[cid] = {
                    "entry": entry,
                    "shares": shares,
                    "target": min(0.99, max(entry + 0.02, fair - 0.01)),
                    "stop": max(0.01, entry - max(0.05, edge)),
                    "edge": edge,
                }

        # Force close remaining at last mid/bid
        for cid, pos in list(open_pos.items()):
            last = conn.execute(
                """
                SELECT best_bid, mid FROM snapshots
                WHERE condition_id=? AND side='YES'
                ORDER BY captured_at DESC LIMIT 1
                """,
                (cid,),
            ).fetchone()
            mark = float(last["best_bid"] or last["mid"] or pos["entry"]) if last else pos["entry"]
            pnl = (mark - pos["entry"]) * pos["shares"]
            trades_pnl.append(pnl)
            edges.append(pos["edge"])
            if pnl > 0:
                wins += 1
            else:
                losses += 1

    total = sum(trades_pnl)
    n = len(trades_pnl)
    return BacktestResult(
        trades=n,
        wins=wins,
        losses=losses,
        total_pnl=total,
        hit_rate=(wins / n) if n else None,
        avg_edge=(sum(edges) / len(edges)) if edges else None,
        max_drawdown=_equity_drawdown(trades_pnl),
        notes=(
            "Snapshot replay using stored Elo ratings and YES books. "
            "Collect more snapshots over time for meaningful results. "
            "Look-ahead limited by using ratings table as-of rebuild schedule."
        ),
    )


def write_report(result: BacktestResult, settings: Settings | None = None) -> str:
    settings = settings or get_settings()
    path = settings.data_dir / "processed" / f"backtest_{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result.to_dict(), indent=2), encoding="utf-8")
    return str(path)
