"""
Season-to-date: reddit_consensus_no_big_fav on all final 2026 REG games so far.

Anti-leak:
  - Fresh Arctic Shift pull (not 2025 cache)
  - Only games with final scores
  - Strategy uses pre-kickoff posts only (7-day lookback)
"""

from __future__ import annotations

import json
import logging
from dataclasses import asdict
from datetime import date, datetime, timezone
from pathlib import Path

from nflbets.backtest.runner import run_strategy_backtest
from nflbets.backtest.season_data import fetch_arctic_shift_multi
from nflbets.config import get_settings
from nflbets.ingest.nflverse_odds import games_as_records
from nflbets.strategies import StrategyContext, get
from reddit_consensus.config import RAW_DIR

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("season_to_date_2026")

# 7 days before first 2026 kickoff (2026-09-09)
POST_START = date(2026, 9, 2)
OUT_POSTS = RAW_DIR / "posts_season_2026_to_date.json"


def week_from_game_id(game_id: str) -> int | None:
    parts = str(game_id).split("_")
    if len(parts) < 2:
        return None
    try:
        return int(parts[1])
    except ValueError:
        return None


def main() -> None:
    now = datetime.now(timezone.utc)
    # Posts through yesterday UTC so we don't include same-day chatter after late games
    post_end = (now.date())
    log.info("Season-to-date run at %s (UTC); post window %s → %s", now.isoformat(), POST_START, post_end)

    games = games_as_records(season=2026, game_types=("REG",))
    games.sort(key=lambda g: g.get("kickoff") or "")
    weeks = sorted({week_from_game_id(g["game_id"]) for g in games if week_from_game_id(g["game_id"])})
    log.info("Final 2026 REG games so far: %s (weeks %s)", len(games), weeks)
    if not games:
        raise SystemExit("No final 2026 games found")

    log.info("Fetching FRESH Reddit (nflbets + sportsbook NFL) — not using 2025 cache")
    posts, counts = fetch_arctic_shift_multi(
        start=POST_START,
        end=post_end,
        subreddits=["nflbets", "sportsbook"],
    )
    meta = {
        "run": "2026_season_to_date",
        "fetched_at": now.isoformat(),
        "post_window": {"start": POST_START.isoformat(), "end": post_end.isoformat()},
        "subreddits": ["nflbets", "sportsbook"],
        "counts_by_sub": counts,
        "post_count": len(posts),
        "games": len(games),
        "weeks": weeks,
        "anti_leak": [
            "fresh_arctic_pull",
            "no_2025_season_cache",
            "pre_kickoff_posts_only_in_strategy",
            "final_games_only",
        ],
    }
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    OUT_POSTS.write_text(
        json.dumps({"meta": meta, "posts": [asdict(p) for p in posts]}, indent=2),
        encoding="utf-8",
    )
    log.info("Saved posts %s (%s)", OUT_POSTS, len(posts))

    strat = get("reddit_consensus_no_big_fav")
    result = run_strategy_backtest(
        strat,
        games,
        stake_usd=10.0,
        ctx=StrategyContext(posts=posts),
    )
    out_report = (
        get_settings().data_dir
        / "processed"
        / "strategies"
        / "backtest_reddit_consensus_no_big_fav_2026_to_date.json"
    )
    out_report.parent.mkdir(parents=True, exist_ok=True)
    payload = result.to_dict()
    payload["season_to_date"] = meta
    out_report.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    print()
    print("=== 2026 SEASON TO DATE ===")
    print(f"weeks={weeks} games={len(games)} posts={len(posts)} counts={counts}")
    print(
        f"{result.strategy}: decided={len(result.decided)} skipped={result.skipped_games} "
        f"W={result.wins} L={result.losses} hit={result.hit_rate} "
        f"pnl=${result.total_pnl:+.2f}"
    )
    print(f"report: {out_report}")


if __name__ == "__main__":
    main()
