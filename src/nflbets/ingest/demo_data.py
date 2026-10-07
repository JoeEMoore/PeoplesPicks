from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from nflbets.config import Settings, get_settings
from nflbets.db import get_connection
from nflbets.ingest.polymarket import upsert_markets, utc_now


def seed_demo_markets(settings: Settings | None = None) -> dict[str, int]:
    """
    Seed synthetic NFL moneyline markets + books for offline development
    when Polymarket APIs are unreachable (e.g. geo-blocked networks).
    """
    settings = settings or get_settings()
    kick = (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()
    markets = [
        {
            "conditionId": "demo-kc-buf",
            "slug": "nfl-kc-vs-buf-demo",
            "question": "Kansas City Chiefs vs Buffalo Bills",
            "sportsMarketType": "MONEYLINE",
            "active": True,
            "closed": False,
            "clobTokenIds": ["demo-kc-buf-yes", "demo-kc-buf-no"],
            "gameStartTime": kick,
            "_event": {"title": "Kansas City Chiefs vs Buffalo Bills", "startTime": kick},
        },
        {
            "conditionId": "demo-phi-dal",
            "slug": "nfl-phi-vs-dal-demo",
            "question": "Philadelphia Eagles vs Dallas Cowboys",
            "sportsMarketType": "MONEYLINE",
            "active": True,
            "closed": False,
            "clobTokenIds": ["demo-phi-dal-yes", "demo-phi-dal-no"],
            "gameStartTime": kick,
            "_event": {"title": "Philadelphia Eagles vs Dallas Cowboys", "startTime": kick},
        },
        {
            "conditionId": "demo-det-gb",
            "slug": "nfl-det-vs-gb-demo",
            "question": "Detroit Lions vs Green Bay Packers",
            "sportsMarketType": "MONEYLINE",
            "active": True,
            "closed": False,
            "clobTokenIds": ["demo-det-gb-yes", "demo-det-gb-no"],
            "gameStartTime": kick,
            "_event": {"title": "Detroit Lions vs Green Bay Packers", "startTime": kick},
        },
    ]
    n_markets = upsert_markets(markets, settings)

    # Intentionally mispriced books so scan finds edges against default Elo.
    books = [
        ("demo-kc-buf", "demo-kc-buf-yes", "YES", 0.48, 0.50),
        ("demo-kc-buf", "demo-kc-buf-no", "NO", 0.48, 0.50),
        ("demo-phi-dal", "demo-phi-dal-yes", "YES", 0.40, 0.42),
        ("demo-phi-dal", "demo-phi-dal-no", "NO", 0.56, 0.58),
        ("demo-det-gb", "demo-det-gb-yes", "YES", 0.55, 0.57),
        ("demo-det-gb", "demo-det-gb-no", "NO", 0.41, 0.43),
    ]
    now = utc_now()
    n_snaps = 0
    with get_connection(settings) as conn:
        for condition_id, token_id, side, bid, ask in books:
            mid = (bid + ask) / 2
            conn.execute(
                """
                INSERT INTO snapshots (
                    condition_id, token_id, side, best_bid, best_ask, mid,
                    bid_depth, ask_depth, last_trade_price, volume, captured_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    condition_id,
                    token_id,
                    side,
                    bid,
                    ask,
                    mid,
                    200.0,
                    200.0,
                    mid,
                    10000.0,
                    now,
                ),
            )
            n_snaps += 1
            # Second older snapshot for backtest path variety
            earlier = (datetime.now(timezone.utc) - timedelta(hours=6)).isoformat()
            conn.execute(
                """
                INSERT INTO snapshots (
                    condition_id, token_id, side, best_bid, best_ask, mid,
                    bid_depth, ask_depth, last_trade_price, volume, captured_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    condition_id,
                    token_id,
                    side,
                    max(0.01, bid - 0.03),
                    max(0.02, ask - 0.03),
                    mid - 0.03,
                    150.0,
                    150.0,
                    mid - 0.03,
                    8000.0,
                    earlier,
                ),
            )
            n_snaps += 1

        # Fix home/away for demos (parser order may swap)
        conn.execute(
            "UPDATE markets SET home_team='KC', away_team='BUF' WHERE condition_id='demo-kc-buf'"
        )
        conn.execute(
            "UPDATE markets SET home_team='PHI', away_team='DAL' WHERE condition_id='demo-phi-dal'"
        )
        conn.execute(
            "UPDATE markets SET home_team='DET', away_team='GB' WHERE condition_id='demo-det-gb'"
        )

    raw_path = settings.data_dir / "raw" / "demo_markets.json"
    raw_path.write_text(json.dumps(markets, indent=2), encoding="utf-8")
    return {"markets": n_markets, "snapshots": n_snaps}
