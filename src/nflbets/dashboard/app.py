from __future__ import annotations

import streamlit as st

from nflbets.config import get_settings
from nflbets.db import get_connection
from nflbets.paper.ledger import status_summary


def main() -> None:
    st.set_page_config(page_title="nflBets", layout="wide")
    st.title("nflBets")
    st.caption(
        "Personal research tool. Suggestions are not guaranteed profit. "
        "Model-first edge vs Polymarket; paper trade before live."
    )
    settings = get_settings()

    col1, col2, col3 = st.columns(3)
    with get_connection(settings) as conn:
        n_markets = conn.execute("SELECT COUNT(*) AS c FROM markets").fetchone()["c"]
        n_snaps = conn.execute("SELECT COUNT(*) AS c FROM snapshots").fetchone()["c"]
        n_signals = conn.execute("SELECT COUNT(*) AS c FROM signals").fetchone()["c"]
    col1.metric("Markets", n_markets)
    col2.metric("Snapshots", n_snaps)
    col3.metric("Signals", n_signals)

    st.subheader("Latest signals")
    with get_connection(settings) as conn:
        signals = conn.execute(
            """
            SELECT id, side, edge, entry_ask, fair_prob, target_sell, stop_price,
                   rationale, created_at
            FROM signals
            ORDER BY id DESC
            LIMIT 50
            """
        ).fetchall()
    st.dataframe([dict(r) for r in signals], use_container_width=True)

    st.subheader("Paper book")
    summary = status_summary(settings)
    st.write(
        {
            "open": summary["open_count"],
            "closed": summary["closed_count"],
            "realized_pnl": summary["realized_pnl"],
            "hit_rate": summary["hit_rate"],
        }
    )
    st.dataframe(summary["open_trades"], use_container_width=True)

    st.subheader("Active markets")
    with get_connection(settings) as conn:
        markets = conn.execute(
            """
            SELECT home_team, away_team, market_type, game_start_time, question
            FROM markets
            WHERE active=1
            ORDER BY game_start_time IS NULL, game_start_time
            LIMIT 100
            """
        ).fetchall()
    st.dataframe([dict(r) for r in markets], use_container_width=True)


main()
