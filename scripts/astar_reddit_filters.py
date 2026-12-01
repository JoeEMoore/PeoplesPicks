"""
A* search over Reddit consensus FilterConfig knobs.

Season split (defaults):
  - Train: completed_seasons() minus latest completed season
  - Search holdout (h): that reserved latest completed season (REG)
  - Blind holdout: 2026 W1–W4 — only after search freezes (--blind-after)

Requires cached season posts under RAW_DIR
(posts_season_{year}_nflbets_sportsbook.json). Does not refetch Reddit
unless --force-fetch is explicitly passed (default: refuse missing caches).

Builds one shared odds_index for the process; never rebuilds per node.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

# Allow running as `python scripts/astar_reddit_filters.py`
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from nflbets.backtest.runner import run_strategy_backtest
from nflbets.config import get_settings
from nflbets.ingest.nflverse_odds import build_odds_index, games_as_records
from nflbets.search.astar import run_astar
from nflbets.search.filter_config import FilterConfig
from nflbets.strategies import StrategyContext, get
from nflbets.strategies.reddit_consensus_parametric.strategy import make_strategy
from reddit_consensus.config import RAW_DIR
from reddit_consensus.scrape import load_posts

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("astar_reddit_filters")


def _load_seasons_helpers():
    """Import helpers from the multi-season backtest script (not a package)."""
    import importlib.util

    path = ROOT / "scripts" / "backtest_reddit_consensus_seasons.py"
    spec = importlib.util.spec_from_file_location(
        "backtest_reddit_consensus_seasons", path
    )
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Cannot load {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _completed_seasons() -> list[int]:
    return _load_seasons_helpers().completed_seasons()


def posts_path(season: int) -> Path:
    return RAW_DIR / f"posts_season_{season}_nflbets_sportsbook.json"


def require_post_caches(seasons: list[int]) -> None:
    missing = [y for y in seasons if not posts_path(y).exists()]
    if missing:
        paths = ", ".join(str(posts_path(y)) for y in missing)
        raise SystemExit(
            "Missing season post caches — full A* search cannot run without them. "
            f"Absent seasons: {missing}. Expected files: {paths}. "
            "Implement/tests can still run offline; do not claim search success. "
            "Refusing to refetch unless you pass --force-fetch (explicit)."
        )


def load_season_posts(season: int) -> list[Any]:
    path = posts_path(season)
    posts, meta = load_posts(path)
    log.info(
        "Loaded %s posts for season %s from %s (meta keys=%s)",
        len(posts),
        season,
        path.name,
        sorted(meta.keys())[:8],
    )
    return posts


def default_season_split(
    seasons: list[int] | None = None,
) -> tuple[list[int], int]:
    """Train = all but latest completed; search holdout = latest completed."""
    seasons = list(seasons) if seasons else _completed_seasons()
    if len(seasons) < 2:
        raise SystemExit(
            f"Need at least 2 completed seasons for train/holdout split; got {seasons}"
        )
    seasons = sorted(seasons)
    holdout = seasons[-1]
    train = seasons[:-1]
    return train, holdout


def week_from_game_id(game_id: str) -> int | None:
    parts = str(game_id).split("_")
    if len(parts) < 2:
        return None
    try:
        return int(parts[1])
    except ValueError:
        return None


def load_blind_2026_w1_w4() -> tuple[list[dict], list[Any]]:
    """Blind claim holdout — never used inside search h."""
    cache = RAW_DIR / "posts_holdout_2026_w1_w4.json"
    if not cache.exists():
        raise SystemExit(
            f"Blind holdout post cache missing: {cache}. "
            "Run scripts/holdout_2026_w1_w4.py once to build it, or skip --blind-after."
        )
    posts, _meta = load_posts(cache)
    all_games = games_as_records(season=2026, game_types=("REG",))
    weeks = {1, 2, 3, 4}
    games = [
        g
        for g in all_games
        if week_from_game_id(g.get("game_id") or "") in weeks
    ]
    games.sort(key=lambda g: g.get("kickoff") or "")
    return games, posts


def baseline_compare(
    *,
    games: list[dict],
    posts: list[Any],
    odds_index: dict,
    stake_usd: float,
    names: list[str],
) -> dict[str, Any]:
    ctx = StrategyContext(posts=posts)
    out: dict[str, Any] = {}
    for name in names:
        result = run_strategy_backtest(
            get(name),
            games,
            stake_usd=stake_usd,
            ctx=ctx,
            odds_index=odds_index,
        )
        out[name] = {
            "decided": len(result.decided),
            "wins": result.wins,
            "losses": result.losses,
            "hit_rate": result.hit_rate,
            "pnl": result.total_pnl,
            "skipped": result.skipped_games,
        }
    return out


def write_markdown_summary(path: Path, payload: dict[str, Any]) -> None:
    best = payload.get("best") or {}
    cfg = best.get("config") or {}
    lines = [
        "# A* Reddit filter search summary",
        "",
        f"- Run at: `{payload.get('run_at')}`",
        f"- Train seasons: `{payload.get('train_seasons')}`",
        f"- Search holdout season: `{payload.get('search_holdout_season')}`",
        f"- Expansions: `{payload.get('expansions')}`",
        f"- Evaluations: `{payload.get('evaluations')}`",
        "",
        "## Best config",
        "",
        "```json",
        json.dumps(cfg, indent=2),
        "```",
        "",
        f"- train_pnl: `{best.get('train_pnl')}`",
        f"- search_holdout_pnl: `{best.get('holdout_pnl')}`",
        f"- max_dd: `{best.get('max_dd')}`",
        f"- decided: `{best.get('decided')}`",
        f"- f/g/h: `{best.get('f')}` / `{best.get('g')}` / `{best.get('h')}`",
        "",
    ]
    blind = payload.get("blind_holdout")
    if blind:
        lines += [
            "## Blind holdout (2026 W1–W4) — not used in search",
            "",
            "```json",
            json.dumps(blind, indent=2),
            "```",
            "",
        ]
    baselines = payload.get("baselines")
    if baselines:
        lines += [
            "## Baselines (search-holdout season)",
            "",
            "```json",
            json.dumps(baselines, indent=2),
            "```",
            "",
        ]
    path.write_text("\n".join(lines), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="A* search over Reddit consensus filter configs"
    )
    parser.add_argument(
        "--budget",
        type=int,
        default=300,
        help="Expansion budget (acceptance smoke: 100; MVP default: 300)",
    )
    parser.add_argument("--lambda-dd", type=float, default=1.0)
    parser.add_argument("--min-bets", type=int, default=100)
    parser.add_argument("--stake", type=float, default=10.0)
    parser.add_argument(
        "--train-seasons",
        type=int,
        nargs="*",
        default=None,
        help="Override train seasons (default: completed minus latest)",
    )
    parser.add_argument(
        "--holdout-season",
        type=int,
        default=None,
        help="Override search holdout season (default: latest completed)",
    )
    parser.add_argument(
        "--seasons",
        type=int,
        nargs="*",
        default=None,
        help="Completed seasons pool for default split",
    )
    parser.add_argument(
        "--reg-only",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="REG games only (default true)",
    )
    parser.add_argument(
        "--force-fetch",
        action="store_true",
        help="Allow refetch of missing caches (default: stop with clear message)",
    )
    parser.add_argument(
        "--blind-after",
        action="store_true",
        help="After search, evaluate frozen best on 2026 W1–W4 once",
    )
    parser.add_argument(
        "--compare-baselines",
        action="store_true",
        help="Compare baselines on search-holdout season after search",
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=None,
        help="Artifact directory (default: data/processed/search)",
    )
    parser.add_argument("--markdown", action="store_true")
    parser.add_argument(
        "--plateau-patience",
        type=int,
        default=50,
        help="Stop if no f improvement for N expansions",
    )
    args = parser.parse_args()

    if args.train_seasons is not None and args.holdout_season is not None:
        train_seasons = sorted(args.train_seasons)
        holdout_season = args.holdout_season
    else:
        train_seasons, holdout_season = default_season_split(args.seasons)
        if args.train_seasons is not None:
            train_seasons = sorted(args.train_seasons)
        if args.holdout_season is not None:
            holdout_season = args.holdout_season

    needed = sorted(set(train_seasons) | {holdout_season})
    log.info(
        "Season split: train=%s search_holdout=%s blind=2026_W1-W4(after freeze)",
        train_seasons,
        holdout_season,
    )

    if not args.force_fetch:
        require_post_caches(needed)
    else:
        # Explicit opt-in only — still prefer cache when present.
        seasons_mod = _load_seasons_helpers()
        for y in needed:
            if posts_path(y).exists():
                continue
            _first, _last, post_start, post_end = seasons_mod.season_bounds(y)
            seasons_mod.load_or_fetch_posts(
                y, post_start, post_end, force_fetch=True
            )

    game_types = ("REG",) if args.reg_only else ("REG", "WC", "DIV", "CON", "SB")
    train_games: dict[int, list[dict]] = {}
    train_posts: dict[int, list] = {}
    for y in train_seasons:
        train_games[y] = games_as_records(season=y, game_types=game_types)
        train_posts[y] = load_season_posts(y)

    holdout_games = {holdout_season: games_as_records(season=holdout_season, game_types=game_types)}
    holdout_posts = {holdout_season: load_season_posts(holdout_season)}

    log.info("Building shared odds_index once for this process")
    odds_index = build_odds_index()

    result = run_astar(
        train_games_by_season=train_games,
        train_posts_by_season=train_posts,
        holdout_games=holdout_games,
        holdout_posts=holdout_posts,
        odds_index=odds_index,
        budget=args.budget,
        lambda_dd=args.lambda_dd,
        min_bets=args.min_bets,
        stake_usd=args.stake,
        plateau_patience=args.plateau_patience,
    )

    settings = get_settings()
    out_dir = args.out_dir or (settings.data_dir / "processed" / "search")
    out_dir.mkdir(parents=True, exist_ok=True)

    best_payload = result.best.to_dict() if result.best else None
    run_at = datetime.now(timezone.utc).isoformat()
    log_payload: dict[str, Any] = {
        "run_at": run_at,
        "train_seasons": train_seasons,
        "search_holdout_season": holdout_season,
        "reg_only": args.reg_only,
        "expansions": result.expansions,
        "evaluations": result.evaluations,
        "memo_hits": result.memo_hits,
        "hyperparameters": result.hyperparameters,
        "goals": [g.to_dict() for g in result.goals],
        "log": result.log,
        "best": best_payload,
    }

    if args.compare_baselines and result.best is not None:
        h_games = holdout_games[holdout_season]
        h_posts = holdout_posts[holdout_season]
        baselines = baseline_compare(
            games=h_games,
            posts=h_posts,
            odds_index=odds_index,
            stake_usd=args.stake,
            names=[
                "reddit_consensus",
                "reddit_consensus_no_big_fav",
                "reddit_consensus_no_extremes",
            ],
        )
        # Also score frozen best parametric on holdout season alone.
        best_strat = make_strategy(FilterConfig.from_dict(result.best.config.to_dict()))
        best_hold = run_strategy_backtest(
            best_strat,
            h_games,
            stake_usd=args.stake,
            ctx=StrategyContext(posts=h_posts),
            odds_index=odds_index,
        )
        baselines["astar_best_parametric"] = {
            "decided": len(best_hold.decided),
            "wins": best_hold.wins,
            "losses": best_hold.losses,
            "hit_rate": best_hold.hit_rate,
            "pnl": best_hold.total_pnl,
            "skipped": best_hold.skipped_games,
        }
        log_payload["baselines"] = baselines

    if args.blind_after and result.best is not None:
        b_games, b_posts = load_blind_2026_w1_w4()
        blind_strat = make_strategy(result.best.config)
        blind_res = run_strategy_backtest(
            blind_strat,
            b_games,
            stake_usd=args.stake,
            ctx=StrategyContext(posts=b_posts),
            odds_index=odds_index,
        )
        blind_baselines = baseline_compare(
            games=b_games,
            posts=b_posts,
            odds_index=odds_index,
            stake_usd=args.stake,
            names=[
                "reddit_consensus",
                "reddit_consensus_no_big_fav",
                "reddit_consensus_no_extremes",
            ],
        )
        log_payload["blind_holdout"] = {
            "window": "2026_w1_w4",
            "note": "Computed once post-search; never used inside neighbor acceptance or h",
            "astar_best": {
                "decided": len(blind_res.decided),
                "wins": blind_res.wins,
                "losses": blind_res.losses,
                "hit_rate": blind_res.hit_rate,
                "pnl": blind_res.total_pnl,
                "skipped": blind_res.skipped_games,
            },
            "baselines": blind_baselines,
        }
        log.info(
            "Blind 2026 W1–W4 astar_best pnl=%+.2f bets=%s",
            blind_res.total_pnl,
            len(blind_res.decided),
        )

    best_path = out_dir / "astar_best.json"
    log_path = out_dir / "astar_log.json"
    best_path.write_text(
        json.dumps(
            {
                "run_at": run_at,
                "train_seasons": train_seasons,
                "search_holdout_season": holdout_season,
                "best": best_payload,
                "registry_note": (
                    "Do not register reddit_consensus_astar unless blind metrics "
                    "are reviewed and acceptable."
                ),
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    log_path.write_text(json.dumps(log_payload, indent=2, default=str), encoding="utf-8")
    log.info("Wrote %s", best_path)
    log.info("Wrote %s", log_path)

    if args.markdown:
        md_path = out_dir / "astar_summary.md"
        write_markdown_summary(md_path, log_payload)
        log.info("Wrote %s", md_path)

    if result.best:
        print(
            f"best f={result.best.f:.2f} train_pnl={result.best.train_pnl:+.2f} "
            f"holdout_pnl={result.best.holdout_pnl:+.2f} decided={result.best.decided} "
            f"config={result.best.config.to_dict()}"
        )
    else:
        print("No best config found")


if __name__ == "__main__":
    main()
