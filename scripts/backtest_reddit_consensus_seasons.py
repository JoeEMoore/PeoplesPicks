"""
Backtest reddit_consensus(+filters) across the last 5 completed NFL seasons.

Anti-leak:
  - Per-season Arctic Shift pull (nflbets + sportsbook NFL), cached separately
  - Post window: 7 days before Week 1 through last game day
  - Strategy drops post-kickoff posts (7-day lookback)
  - Final REG(+playoff) games only via nflverse
"""

from __future__ import annotations

import argparse
import json
import logging
from dataclasses import asdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from nflbets.backtest.runner import run_strategy_backtest
from nflbets.backtest.season_data import fetch_arctic_shift_multi
from nflbets.config import get_settings
from nflbets.ingest.nflverse_odds import games_as_records, load_games_csv
from nflbets.strategies import StrategyContext, available, get
from reddit_consensus.config import RAW_DIR
from reddit_consensus.scrape import load_posts

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("backtest_reddit_seasons")

STRATEGIES = [
    "reddit_consensus",
    "reddit_consensus_no_big_fav",
    "reddit_consensus_no_extremes",
]
# nflverse uses WC/DIV/CON/SB, not a literal "POST"
GAME_TYPES = ("REG", "WC", "DIV", "CON", "SB")
SUBREDDITS = ["nflbets", "sportsbook"]
LOOKBACK_DAYS = 7
STAKE = 10.0


def completed_seasons(as_of: date | None = None) -> list[int]:
    """Last 5 seasons that are fully final in nflverse (exclude in-progress)."""
    as_of = as_of or datetime.now(timezone.utc).date()
    df = load_games_csv()
    years: list[int] = []
    for season in sorted(int(s) for s in df["season"].unique()):
        s = df[df["season"] == season]
        reg = s[s["game_type"] == "REG"]
        if len(reg) < 250:
            continue
        final = s[s["home_score"].notna() & s["away_score"].notna()]
        # Complete: every scheduled game has a score
        if len(final) < len(s):
            continue
        # Modern seasons should include a Super Bowl row
        if season >= 2021 and "SB" not in set(s["game_type"].astype(str)):
            continue
        years.append(season)
    return years[-5:]


def season_bounds(season: int) -> tuple[date, date, date, date]:
    """
    Returns (first_gameday, last_gameday, post_start, post_end).
    post_start = first_gameday - LOOKBACK_DAYS; post_end = last_gameday.
    """
    df = load_games_csv(seasons=(season,))
    df = df[df["game_type"].isin(list(GAME_TYPES))]
    days = [date.fromisoformat(str(d)[:10]) for d in df["gameday"].dropna()]
    first, last = min(days), max(days)
    return first, last, first - timedelta(days=LOOKBACK_DAYS), last


def posts_path(season: int) -> Path:
    return RAW_DIR / f"posts_season_{season}_nflbets_sportsbook.json"


def report_path(strategy: str, season: int) -> Path:
    return (
        get_settings().data_dir
        / "processed"
        / "strategies"
        / f"backtest_{strategy}_{season}.json"
    )


def cache_covers_window(meta: dict[str, Any], post_start: date, post_end: date) -> bool:
    """True if cached window fully covers [post_start, post_end]."""
    start_s = meta.get("start") or (meta.get("post_window") or {}).get("start")
    end_s = meta.get("end") or (meta.get("post_window") or {}).get("end")
    if not start_s or not end_s:
        return False
    try:
        c_start = date.fromisoformat(str(start_s)[:10])
        c_end = date.fromisoformat(str(end_s)[:10])
    except ValueError:
        return False
    return c_start <= post_start and c_end >= post_end


def _write_posts_cache(path: Path, posts: list[Any], meta: dict[str, Any]) -> None:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"meta": meta, "posts": [asdict(p) for p in posts]}, indent=2),
        encoding="utf-8",
    )


def load_or_fetch_posts(
    season: int,
    post_start: date,
    post_end: date,
    *,
    force_fetch: bool = False,
    allow_short_cache: bool = True,
) -> tuple[list[Any], dict[str, Any], bool]:
    """
    Returns (posts, meta, fetched_fresh).
    Reuses same-season cache when window covers; optionally extends a short front.
    """
    from reddit_consensus.scrape import merge_posts

    path = posts_path(season)
    if path.exists() and not force_fetch:
        posts, meta = load_posts(path)
        if cache_covers_window(meta, post_start, post_end):
            log.info(
                "Reusing season %s cache %s (%s posts, window ok)",
                season,
                path.name,
                len(posts),
            )
            return posts, meta, False

        start_s = meta.get("start") or (meta.get("post_window") or {}).get("start")
        end_s = meta.get("end") or (meta.get("post_window") or {}).get("end")
        try:
            c_start = date.fromisoformat(str(start_s)[:10]) if start_s else None
            c_end = date.fromisoformat(str(end_s)[:10]) if end_s else None
        except ValueError:
            c_start, c_end = None, None

        # Extend missing front/back instead of full re-pull when possible
        if c_start and c_end and c_end >= post_end and c_start > post_start:
            gap_end = c_start - timedelta(days=1)
            log.info(
                "Season %s cache misses lookback %s→%s; fetching gap only",
                season,
                post_start,
                gap_end,
            )
            extra, gap_counts = fetch_arctic_shift_multi(
                start=post_start,
                end=gap_end,
                subreddits=SUBREDDITS,
            )
            merged = sorted(merge_posts(posts, extra), key=lambda p: p.created_utc)
            old_counts = dict(meta.get("counts_by_sub") or {})
            counts = {
                sub: int(old_counts.get(sub, 0)) + int(gap_counts.get(sub, 0))
                for sub in SUBREDDITS
            }
            meta = {
                **meta,
                "season": season,
                "start": post_start.isoformat(),
                "end": max(c_end, post_end).isoformat(),
                "counts_by_sub": counts,
                "post_count": len(merged),
                "extended_front": {
                    "start": post_start.isoformat(),
                    "end": gap_end.isoformat(),
                    "counts_by_sub": gap_counts,
                    "added": len(extra),
                },
                "fetched_at": datetime.now(timezone.utc).isoformat(),
            }
            _write_posts_cache(path, merged, meta)
            log.info("Extended %s → %s posts", path.name, len(merged))
            return merged, meta, True

        if allow_short_cache and posts and meta.get("season") == season:
            log.warning(
                "Reusing short season %s cache (need %s→%s, have %s→%s) — Week-1 lookback may be thin",
                season,
                post_start,
                post_end,
                start_s,
                end_s,
            )
            meta = {**meta, "short_lookback_warning": True}
            return posts, meta, False

        log.warning(
            "Season %s cache unusable (need %s→%s, have %s→%s); full re-fetch",
            season,
            post_start,
            post_end,
            start_s,
            end_s,
        )

    log.info(
        "Fetching Arctic Shift %s: r/%s %s → %s",
        season,
        "+".join(SUBREDDITS),
        post_start,
        post_end,
    )
    posts, counts = fetch_arctic_shift_multi(
        start=post_start,
        end=post_end,
        subreddits=SUBREDDITS,
    )
    incomplete = any(
        (c == 0 and (post_end - post_start).days > 30) for c in counts.values()
    )
    meta = {
        "season": season,
        "start": post_start.isoformat(),
        "end": post_end.isoformat(),
        "source": "arctic_shift",
        "subreddits": SUBREDDITS,
        "counts_by_sub": counts,
        "post_count": len(posts),
        "nfl_only": True,
        "fetched_at": datetime.now(timezone.utc).isoformat(),
        "possibly_incomplete": incomplete,
        "anti_leak": [
            "per_season_arctic_pull",
            "no_cross_season_cache",
            "pre_kickoff_posts_only_in_strategy",
            "final_games_only",
        ],
    }
    _write_posts_cache(path, posts, meta)
    log.info("Saved %s (%s posts, counts=%s)", path, len(posts), counts)
    return posts, meta, True


def run_season(
    season: int,
    *,
    strategies: list[str],
    force_fetch: bool = False,
    reg_only: bool = False,
) -> dict[str, Any]:
    first, last, post_start, post_end = season_bounds(season)
    types = ("REG",) if reg_only else GAME_TYPES
    games = games_as_records(season=season, game_types=types)
    log.info(
        "Season %s: games=%s (%s) gamedays %s→%s posts %s→%s",
        season,
        len(games),
        "+".join(types),
        first,
        last,
        post_start,
        post_end,
    )
    posts, meta, fetched = load_or_fetch_posts(
        season, post_start, post_end, force_fetch=force_fetch
    )
    ctx = StrategyContext(posts=posts)
    results: dict[str, Any] = {}
    for name in strategies:
        strat = get(name)
        result = run_strategy_backtest(strat, games, stake_usd=STAKE, ctx=ctx)
        out = report_path(name, season)
        out.parent.mkdir(parents=True, exist_ok=True)
        payload = result.to_dict()
        payload["season"] = season
        payload["games"] = len(games)
        payload["game_types"] = list(types)
        payload["reddit"] = {
            **meta,
            "loaded_posts": len(posts),
            "fetched_fresh": fetched,
            "cache_path": str(posts_path(season)),
        }
        out.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        results[name] = {
            "season": season,
            "bets": len(result.decided),
            "wins": result.wins,
            "losses": result.losses,
            "hit_rate": result.hit_rate,
            "pnl": result.total_pnl,
            "skipped": result.skipped_games,
            "report": str(out),
        }
        log.info(
            "%s %s: bets=%s W=%s L=%s hit=%.3f pnl=%+.2f skipped=%s",
            season,
            name,
            results[name]["bets"],
            results[name]["wins"],
            results[name]["losses"],
            results[name]["hit_rate"] or 0.0,
            results[name]["pnl"] or 0.0,
            results[name]["skipped"],
        )
    return {
        "season": season,
        "games": len(games),
        "posts": len(posts),
        "reddit_meta": meta,
        "fetched_fresh": fetched,
        "strategies": results,
    }


def print_summary(rows: list[dict[str, Any]], strategy: str) -> None:
    print()
    print(f"=== {strategy} ===")
    print(f"{'season':>6} {'bets':>5} {'W-L':>9} {'hit%':>7} {'P&L':>10} {'skip':>5}")
    tot_b = tot_w = tot_l = tot_skip = 0
    tot_pnl = 0.0
    profitable: list[int] = []
    for row in rows:
        s = row["strategies"][strategy]
        bets, w, l, skip = s["bets"], s["wins"], s["losses"], s["skipped"]
        pnl = float(s["pnl"] or 0.0)
        hit = (100.0 * w / bets) if bets else 0.0
        print(
            f"{s['season']:6d} {bets:5d} {w:3d}-{l:<3d} {hit:6.1f}% "
            f"${pnl:+9.2f} {skip:5d}"
        )
        tot_b += bets
        tot_w += w
        tot_l += l
        tot_skip += skip
        tot_pnl += pnl
        if pnl > 0:
            profitable.append(s["season"])
    hit_tot = (100.0 * tot_w / tot_b) if tot_b else 0.0
    print(
        f"{'TOTAL':>6} {tot_b:5d} {tot_w:3d}-{tot_l:<3d} {hit_tot:6.1f}% "
        f"${tot_pnl:+9.2f} {tot_skip:5d}"
    )
    print(f"Profitable seasons: {profitable or 'none'}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--seasons", type=int, nargs="*", default=None)
    parser.add_argument(
        "--strategies",
        nargs="*",
        default=STRATEGIES,
        help=f"default: {STRATEGIES}",
    )
    parser.add_argument("--force-fetch", action="store_true")
    parser.add_argument(
        "--with-playoffs",
        action="store_true",
        help="Include WC/DIV/CON/SB (default: REG only, matches known 2025 sanity)",
    )
    parser.add_argument("--sanity-2025", action="store_true", help="Quick 2025 REG-only check")
    args = parser.parse_args()

    known = set(available())
    for name in args.strategies:
        if name not in known:
            raise SystemExit(f"Strategy {name!r} not in registry. Available: {sorted(known)}")

    if args.sanity_2025:
        seasons = [2025]
        reg_only = True
    else:
        seasons = args.seasons or completed_seasons()
        reg_only = not args.with_playoffs

    log.info("Seasons=%s strategies=%s reg_only=%s", seasons, args.strategies, reg_only)
    print(f"Confirmed seasons: {seasons}")
    print(f"Strategies in registry: {[n for n in args.strategies if n in known]}")

    season_rows: list[dict[str, Any]] = []
    for y in seasons:
        season_rows.append(
            run_season(
                y,
                strategies=args.strategies,
                force_fetch=args.force_fetch,
                reg_only=reg_only,
            )
        )

    for name in args.strategies:
        print_summary(season_rows, name)

    # Note incomplete Arctic pulls
    for row in season_rows:
        meta = row.get("reddit_meta") or {}
        counts = meta.get("counts_by_sub") or {}
        if meta.get("possibly_incomplete") or any(v == 0 for v in counts.values()):
            print(
                f"NOTE: season {row['season']} Reddit pull may be incomplete: "
                f"counts={counts} posts={row['posts']}"
            )

    summary_path = (
        get_settings().data_dir / "processed" / "strategies" / "backtest_reddit_consensus_5yr_summary.json"
    )
    summary_path.parent.mkdir(parents=True, exist_ok=True)
    summary_path.write_text(
        json.dumps(
            {
                "run_at": datetime.now(timezone.utc).isoformat(),
                "seasons": seasons,
                "strategies": args.strategies,
                "reg_only": reg_only,
                "stake_usd": STAKE,
                "results": season_rows,
            },
            indent=2,
            default=str,
        ),
        encoding="utf-8",
    )
    print(f"\nSummary written: {summary_path}")


if __name__ == "__main__":
    main()
