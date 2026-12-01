"""Evaluate a FilterConfig on train + search-holdout seasons (shared odds index)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from nflbets.backtest.harness import _equity_drawdown
from nflbets.backtest.runner import run_strategy_backtest
from nflbets.search.filter_config import FilterConfig, complexity
from nflbets.strategies.base import SettledTrade, StrategyContext, StrategyResult
from nflbets.strategies.reddit_consensus_parametric.strategy import (
    CONSENSUS_CACHE_KEY,
    make_strategy,
)

# Large penalty when train decided bets fall below min_bets (non-goal / sparse).
SPARSITY_PENALTY = 1_000_000.0

# MVP defaults
DEFAULT_LAMBDA_DD = 1.0
DEFAULT_MIN_BETS = 100
DEFAULT_STAKE_USD = 10.0


@dataclass
class EvalResult:
    config: FilterConfig
    g: float
    h: float
    f: float
    train_pnl: float
    holdout_pnl: float
    max_dd: float
    decided: int
    holdout_decided: int = 0
    sparsity_penalty: float = 0.0
    complexity: int = 0
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "config": self.config.to_dict(),
            "g": self.g,
            "h": self.h,
            "f": self.f,
            "train_pnl": self.train_pnl,
            "holdout_pnl": self.holdout_pnl,
            "max_dd": self.max_dd,
            "decided": self.decided,
            "holdout_decided": self.holdout_decided,
            "sparsity_penalty": self.sparsity_penalty,
            "complexity": self.complexity,
            "details": self.details,
        }


def max_drawdown_from_trades(trades: list[SettledTrade]) -> float:
    """Kickoff-ordered equity drawdown over settled trades with PnL."""
    settled = [t for t in trades if t.pnl_usd is not None]
    settled.sort(key=lambda t: (t.kickoff or "", t.game_id or ""))
    return _equity_drawdown([float(t.pnl_usd or 0.0) for t in settled])


def _run_seasons(
    strategy,
    games_by_season: dict[int, list[dict]],
    posts_by_season: dict[int, list],
    *,
    stake_usd: float,
    odds_index: dict,
    consensus_cache: dict | None = None,
) -> tuple[list[SettledTrade], dict[int, StrategyResult]]:
    all_trades: list[SettledTrade] = []
    by_season: dict[int, StrategyResult] = {}
    for season in sorted(games_by_season):
        games = games_by_season[season]
        posts = posts_by_season.get(season) or []
        extras: dict[str, Any] = {}
        if consensus_cache is not None:
            # Per-season nested cache so game_ids stay unique within a season bucket.
            season_cache = consensus_cache.setdefault(season, {})
            extras[CONSENSUS_CACHE_KEY] = season_cache
        ctx = StrategyContext(posts=posts, extras=extras)
        result = run_strategy_backtest(
            strategy,
            games,
            stake_usd=stake_usd,
            ctx=ctx,
            odds_index=odds_index,
        )
        by_season[season] = result
        all_trades.extend(result.trades)
    return all_trades, by_season


def evaluate_config(
    config: FilterConfig,
    *,
    train_games_by_season: dict[int, list[dict]],
    train_posts_by_season: dict[int, list],
    holdout_games: list[dict] | dict[int, list[dict]],
    holdout_posts: list | dict[int, list],
    odds_index: dict,
    stake_usd: float = DEFAULT_STAKE_USD,
    lambda_dd: float = DEFAULT_LAMBDA_DD,
    min_bets: int = DEFAULT_MIN_BETS,
    memo: dict[FilterConfig, EvalResult] | None = None,
    consensus_cache: dict | None = None,
) -> EvalResult:
    """Score one filter config. ``odds_index`` is required for the search path.

    Cost definitions (minimize ``f = g + h``):

    - ``g = -train_pnl + λ * max_dd + sparsity_penalty``
    - ``h = -holdout_pnl`` (signed; profitable holdout lowers cost)
    - sparsity_penalty = SPARSITY_PENALTY when train ``decided < min_bets``

    Optional ``consensus_cache`` memoizes consensus rows per
    ``(season, game_id, lookback_days)`` across search nodes (lookback fixed at 7).
    """
    if odds_index is None:
        raise TypeError("odds_index is required for evaluate_config (shared search cache)")

    if memo is not None and config in memo:
        return memo[config]

    strategy = make_strategy(config)
    train_trades, train_by_season = _run_seasons(
        strategy,
        train_games_by_season,
        train_posts_by_season,
        stake_usd=stake_usd,
        odds_index=odds_index,
        consensus_cache=consensus_cache,
    )

    # Normalize holdout to season maps or a single synthetic season bucket.
    if isinstance(holdout_games, dict):
        h_games_map = holdout_games
        if isinstance(holdout_posts, dict):
            h_posts_map = holdout_posts
        else:
            h_posts_map = {s: holdout_posts for s in h_games_map}
        holdout_trades, holdout_by_season = _run_seasons(
            strategy,
            h_games_map,
            h_posts_map,
            stake_usd=stake_usd,
            odds_index=odds_index,
            consensus_cache=consensus_cache,
        )
    else:
        posts_list = holdout_posts if isinstance(holdout_posts, list) else []
        extras: dict[str, Any] = {}
        if consensus_cache is not None:
            extras[CONSENSUS_CACHE_KEY] = consensus_cache.setdefault(-1, {})
        ctx = StrategyContext(posts=posts_list, extras=extras)
        h_result = run_strategy_backtest(
            strategy,
            holdout_games,
            stake_usd=stake_usd,
            ctx=ctx,
            odds_index=odds_index,
        )
        holdout_trades = list(h_result.trades)
        holdout_by_season = {-1: h_result}

    train_decided = [t for t in train_trades if t.pnl_usd is not None]
    holdout_decided = [t for t in holdout_trades if t.pnl_usd is not None]
    train_pnl = sum(float(t.pnl_usd or 0.0) for t in train_decided)
    holdout_pnl = sum(float(t.pnl_usd or 0.0) for t in holdout_decided)
    max_dd = max_drawdown_from_trades(train_trades)

    sparsity = SPARSITY_PENALTY if len(train_decided) < min_bets else 0.0
    g = -train_pnl + lambda_dd * max_dd + sparsity
    # Documented choice: h = -holdout_pnl (not max(0, -holdout_pnl)).
    h = -holdout_pnl
    f = g + h
    cx = complexity(config)

    result = EvalResult(
        config=config,
        g=g,
        h=h,
        f=f,
        train_pnl=train_pnl,
        holdout_pnl=holdout_pnl,
        max_dd=max_dd,
        decided=len(train_decided),
        holdout_decided=len(holdout_decided),
        sparsity_penalty=sparsity,
        complexity=cx,
        details={
            "train_seasons": {
                str(s): {
                    "decided": len(r.decided),
                    "pnl": r.total_pnl,
                    "wins": r.wins,
                    "losses": r.losses,
                }
                for s, r in train_by_season.items()
            },
            "holdout_seasons": {
                str(s): {
                    "decided": len(r.decided),
                    "pnl": r.total_pnl,
                    "wins": r.wins,
                    "losses": r.losses,
                }
                for s, r in holdout_by_season.items()
            },
            "lambda_dd": lambda_dd,
            "min_bets": min_bets,
            "stake_usd": stake_usd,
            "h_definition": "-holdout_pnl",
        },
    )
    if memo is not None:
        memo[config] = result
    return result


__all__ = [
    "SPARSITY_PENALTY",
    "DEFAULT_LAMBDA_DD",
    "DEFAULT_MIN_BETS",
    "DEFAULT_STAKE_USD",
    "EvalResult",
    "max_drawdown_from_trades",
    "evaluate_config",
]
