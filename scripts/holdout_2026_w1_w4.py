"""
True holdout: reddit_consensus_no_big_fav on 2026 NFL weeks 1–4 only.

Anti-leak rules:
  - Fresh Arctic Shift pull for the 2026 window (not the 2025 season cache)
  - Games: REG weeks 1–4 with final scores only
  - Strategy already uses pre-kickoff posts only (7-day lookback)
  - No week 5+ games (not completed as of run date)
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
log = logging.getLogger("holdout_2026")

# Posts: 7-day strategy lookback before first kickoff (2026-09-09) through last W4 day
POST_START = date(2026, 9, 2)
POST_END = date(2026, 10, 6)
WEEKS = {1, 2, 3, 4}
OUT_POSTS = RAW_DIR / "posts_holdout_2026_w1_w4.json"


def week_from_game_id(game_id: str) -> int | None:
    parts = str(game_id).split("_")
    if len(parts) < 2:
        return None
    try:
        return int(parts[1])
    except ValueError:
        return None


def main() -> None:
    now = datetime.now(timezone.utc).isoformat()
    log.info("Holdout run at %s (UTC)", now)

    all_games = games_as_records(season=2026, game_types=("REG",))
    games = []
    for g in all_games:
        w = week_from_game_id(g.get("game_id") or "")
        if w in WEEKS:
            games.append(g)
    games.sort(key=lambda g: g.get("kickoff") or "")
    log.info("2026 REG weeks %s: %s final games", sorted(WEEKS), len(games))
    assert len(games) == 64, f"expected 64 W1–W4 finals, got {len(games)}"

    # Refuse if any selected game is not final (games_as_records already filters scores)
    for g in games:
        assert g.get("status") in {"STATUS_FINAL", "STATUS_FINAL_OVERTIME"} or g.get(
            "home_score"
        ) is not None

    log.info(
        "Fetching FRESH Reddit (nflbets + sportsbook NFL) %s → %s — not using 2025 cache",
        POST_START,
        POST_END,
    )
    posts, counts = fetch_arctic_shift_multi(
        start=POST_START,
        end=POST_END,
        subreddits=["nflbets", "sportsbook"],
    )
    meta = {
        "holdout": "2026_w1_w4",
        "fetched_at": now,
        "post_window": {"start": POST_START.isoformat(), "end": POST_END.isoformat()},
        "subreddits": ["nflbets", "sportsbook"],
        "counts_by_sub": counts,
        "post_count": len(posts),
        "anti_leak": [
            "fresh_arctic_pull",
            "no_2025_season_cache",
            "pre_kickoff_posts_only_in_strategy",
            "weeks_1_4_final_only",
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
    # Write ONLY to a holdout-specific path — never clobber the season backtest JSON.
    holdout_path = (
        get_settings().data_dir
        / "processed"
        / "strategies"
        / "backtest_reddit_consensus_no_big_fav_2026_w1_w4.json"
    )
    holdout_path.parent.mkdir(parents=True, exist_ok=True)
    payload = result.to_dict()
    payload["holdout"] = meta
    payload["games"] = len(games)
    holdout_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    s = result
    print()
    print("=== HOLDOUT 2026 weeks 1–4 ===")
    print(f"games={len(games)} posts={len(posts)} counts={counts}")
    print(
        f"{s.strategy}: decided={len(s.decided)} skipped={s.skipped_games} "
        f"W={s.wins} L={s.losses} hit={s.hit_rate} pnl=${s.total_pnl:+.2f}"
    )
    print(f"report: {holdout_path}")


if __name__ == "__main__":
    main()
