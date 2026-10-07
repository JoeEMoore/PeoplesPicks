from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from nflbets.config import Settings, get_settings
from nflbets.db import get_connection
from nflbets.signals.edge import TradeSuggestion


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def open_from_suggestion(
    suggestion: TradeSuggestion,
    *,
    signal_id: int | None = None,
    settings: Settings | None = None,
) -> int:
    settings = settings or get_settings()
    fill = min(0.99, suggestion.entry_ask + settings.slippage)
    shares = settings.max_position_usd / fill if fill > 0 else 0
    cost = shares * fill
    with get_connection(settings) as conn:
        cur = conn.execute(
            """
            INSERT INTO paper_trades (
                signal_id, condition_id, token_id, side, entry_price, shares,
                cost_usd, target_sell, stop_price, time_stop, status, opened_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'open', ?)
            """,
            (
                signal_id,
                suggestion.condition_id,
                suggestion.token_id,
                suggestion.side,
                fill,
                shares,
                cost,
                suggestion.target_sell,
                suggestion.stop_price,
                suggestion.time_stop,
                utc_now(),
            ),
        )
        return int(cur.lastrowid)


def open_from_latest_signal(signal_id: int, settings: Settings | None = None) -> int:
    settings = settings or get_settings()
    with get_connection(settings) as conn:
        row = conn.execute("SELECT * FROM signals WHERE id=?", (signal_id,)).fetchone()
        if not row:
            raise ValueError(f"signal {signal_id} not found")
        suggestion = TradeSuggestion(
            condition_id=row["condition_id"],
            question="",
            token_id=row["token_id"],
            side=row["side"],
            entry_ask=row["entry_ask"],
            fair_prob=row["fair_prob"],
            edge=row["edge"],
            target_sell=row["target_sell"],
            stop_price=row["stop_price"],
            time_stop=row["time_stop"],
            size_cap_usd=row["size_cap_usd"],
            rationale=row["rationale"] or "",
        )
    return open_from_suggestion(suggestion, signal_id=signal_id, settings=settings)


def mark_to_market(settings: Settings | None = None) -> list[dict[str, Any]]:
    settings = settings or get_settings()
    out: list[dict[str, Any]] = []
    with get_connection(settings) as conn:
        opens = conn.execute("SELECT * FROM paper_trades WHERE status='open'").fetchall()
        for t in opens:
            snap = conn.execute(
                """
                SELECT best_bid, best_ask, mid FROM snapshots
                WHERE token_id=?
                ORDER BY captured_at DESC LIMIT 1
                """,
                (t["token_id"],),
            ).fetchone()
            mark = None
            if snap:
                mark = snap["best_bid"] if snap["best_bid"] is not None else snap["mid"]
            if mark is None:
                continue
            unrealized = (float(mark) - float(t["entry_price"])) * float(t["shares"])
            out.append(
                {
                    "id": t["id"],
                    "side": t["side"],
                    "entry": t["entry_price"],
                    "mark": mark,
                    "shares": t["shares"],
                    "unrealized_pnl": unrealized,
                    "target": t["target_sell"],
                    "stop": t["stop_price"],
                }
            )
            # Auto-exit rules for paper
            reason = None
            if float(mark) >= float(t["target_sell"] or 1):
                reason = "target"
            elif float(mark) <= float(t["stop_price"] or 0):
                reason = "stop"
            elif t["time_stop"] and utc_now() >= t["time_stop"]:
                reason = "time_stop"
            if reason:
                pnl = (float(mark) - float(t["entry_price"])) * float(t["shares"])
                conn.execute(
                    """
                    UPDATE paper_trades
                    SET status='closed', exit_price=?, exit_reason=?, pnl_usd=?, closed_at=?
                    WHERE id=?
                    """,
                    (mark, reason, pnl, utc_now(), t["id"]),
                )
    return out


def close_trade(trade_id: int, exit_price: float, reason: str = "manual", settings: Settings | None = None) -> None:
    settings = settings or get_settings()
    with get_connection(settings) as conn:
        t = conn.execute("SELECT * FROM paper_trades WHERE id=?", (trade_id,)).fetchone()
        if not t:
            raise ValueError(f"trade {trade_id} not found")
        if t["status"] != "open":
            raise ValueError(f"trade {trade_id} is not open")
        pnl = (exit_price - float(t["entry_price"])) * float(t["shares"])
        conn.execute(
            """
            UPDATE paper_trades
            SET status='closed', exit_price=?, exit_reason=?, pnl_usd=?, closed_at=?
            WHERE id=?
            """,
            (exit_price, reason, pnl, utc_now(), trade_id),
        )


def status_summary(settings: Settings | None = None) -> dict[str, Any]:
    settings = settings or get_settings()
    with get_connection(settings) as conn:
        open_rows = [dict(r) for r in conn.execute("SELECT * FROM paper_trades WHERE status='open'").fetchall()]
        closed = [dict(r) for r in conn.execute("SELECT * FROM paper_trades WHERE status='closed'").fetchall()]
    realized = sum(float(t["pnl_usd"] or 0) for t in closed)
    wins = sum(1 for t in closed if (t["pnl_usd"] or 0) > 0)
    losses = sum(1 for t in closed if (t["pnl_usd"] or 0) <= 0)
    return {
        "open_count": len(open_rows),
        "closed_count": len(closed),
        "realized_pnl": realized,
        "hit_rate": (wins / len(closed)) if closed else None,
        "wins": wins,
        "losses": losses,
        "open_trades": open_rows,
        "closed_trades": closed[-20:],
    }
