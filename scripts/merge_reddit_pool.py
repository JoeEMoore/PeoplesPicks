"""Fetch r/sportsbook (NFL-filtered), merge with cached r/nflbets, write season pool."""

from __future__ import annotations

import json
import logging
from dataclasses import asdict
from datetime import datetime, timezone

from nflbets.backtest.season_data import fetch_arctic_shift_posts, nfl_season_2025_bounds
from reddit_consensus.config import RAW_DIR
from reddit_consensus.scrape import load_posts, merge_posts

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("merge_reddit_pool")


def main() -> None:
    start, end = nfl_season_2025_bounds()
    nflbets_path = RAW_DIR / "posts_season_2025.json"
    sports_raw_path = RAW_DIR / "posts_season_2025_sportsbook_raw.json"
    out_path = RAW_DIR / "posts_season_2025_nflbets_sportsbook.json"

    nflbets, _ = load_posts(nflbets_path)
    log.info("Loaded r/nflbets cache: %s posts", len(nflbets))

    log.info("Fetching r/sportsbook %s → %s (3-day chunks, NFL filter on)...", start, end)
    sportsbook = fetch_arctic_shift_posts(
        start=start,
        end=end,
        subreddit="sportsbook",
        nfl_only=True,
        chunk_days=3,
        limit=100,
    )
    log.info("r/sportsbook NFL-filtered: %s posts", len(sportsbook))

    sports_raw_path.write_text(
        json.dumps(
            {
                "meta": {
                    "subreddit": "sportsbook",
                    "nfl_only": True,
                    "start": start.isoformat(),
                    "end": end.isoformat(),
                    "post_count": len(sportsbook),
                    "fetched_at": datetime.now(timezone.utc).isoformat(),
                },
                "posts": [asdict(p) for p in sportsbook],
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    log.info("Saved sportsbook NFL cache: %s", sports_raw_path)

    merged = sorted(merge_posts(nflbets, sportsbook), key=lambda p: p.created_utc)
    meta = {
        "season": 2025,
        "start": start.isoformat(),
        "end": end.isoformat(),
        "source": "arctic_shift+cache_merge",
        "subreddits": ["nflbets", "sportsbook"],
        "counts_by_sub": {
            "nflbets": len(nflbets),
            "sportsbook_nfl": len(sportsbook),
        },
        "post_count": len(merged),
        "nfl_only": True,
        "merged_at": datetime.now(timezone.utc).isoformat(),
    }
    out_path.write_text(
        json.dumps({"meta": meta, "posts": [asdict(p) for p in merged]}, indent=2),
        encoding="utf-8",
    )
    log.info("Saved merged pool: %s (%s posts)", out_path, len(merged))
    print(json.dumps(meta, indent=2))


if __name__ == "__main__":
    main()
