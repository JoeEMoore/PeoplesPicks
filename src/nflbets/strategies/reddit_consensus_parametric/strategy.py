"""Parametric Reddit consensus driven by ``FilterConfig`` (search nodes)."""

from __future__ import annotations

from typing import Any

from nflbets.search.filter_config import ALL_KINDS, FilterConfig
from nflbets.strategies._reddit_common import (
    parse_kick_ts,
    relevant_posts_for_game,
    top_actionable,
)
from nflbets.strategies.base import StrategyContext, StrategyPick
from nflbets.strategies.reddit_consensus_no_big_fav.strategy import (
    _settlement_american_odds,
)

# StrategyContext.extras key for shared consensus-row memo across search nodes.
CONSENSUS_CACHE_KEY = "consensus_rows_by_game"


class RedditConsensusParametricStrategy:
    """Compose consensus helpers + odds / strength gates from a FilterConfig.

    Not registered in the strategy registry by default — search constructs
    instances via ``make_strategy(config)``.

    When ``ctx.extras[CONSENSUS_CACHE_KEY]`` is a dict, consensus rows for
    ``(game_id, lookback_days)`` are memoized so A* nodes reuse extraction.
    """

    name = "reddit_consensus_parametric"
    description = (
        "Parametric Reddit consensus: kinds, odds band, and strength gates "
        "from FilterConfig (A* search nodes)."
    )

    def __init__(self, config: FilterConfig | None = None) -> None:
        self.config = config or FilterConfig()
        # Match RedditConsensusStrategy attribute surface for allowed_kinds.
        self.allowed_kinds: set[str] | None = set(self.config.allowed_kinds)
        if self.allowed_kinds == set(ALL_KINDS):
            # None = same as raw reddit_consensus (all kinds).
            self.allowed_kinds = None
        self.lookback_days = self.config.lookback_days
        self.min_american_odds = self.config.min_american_odds
        self.max_american_odds = self.config.max_american_odds
        self.min_mentions = self.config.min_mentions
        self.min_weighted_score = self.config.min_weighted_score

    def _consensus_rows(
        self, game: dict[str, Any], ctx: StrategyContext
    ) -> tuple[list[Any], int]:
        """Return (rows, posts_used); memoize by game when cache is provided."""
        from reddit_consensus.consensus import build_consensus

        cache = None
        if ctx.extras is not None:
            cache = ctx.extras.get(CONSENSUS_CACHE_KEY)
        game_id = str(game.get("game_id") or "")
        cache_key = (game_id, self.lookback_days)
        if isinstance(cache, dict) and cache_key in cache:
            rows, posts_used = cache[cache_key]
            return rows, posts_used

        home, away = game["home_team"], game["away_team"]
        kick_ts = parse_kick_ts(game.get("kickoff"))
        relevant = relevant_posts_for_game(
            ctx.posts,
            home=home,
            away=away,
            kick_ts=kick_ts,
            lookback_days=self.lookback_days,
        )
        if not relevant:
            rows, posts_used = [], 0
        else:
            rows = build_consensus(relevant)
            posts_used = len(relevant)

        if isinstance(cache, dict):
            cache[cache_key] = (rows, posts_used)
        return rows, posts_used

    def pick(self, game: dict[str, Any], ctx: StrategyContext) -> StrategyPick | None:
        home, away = game["home_team"], game["away_team"]
        rows, posts_used = self._consensus_rows(game, ctx)
        if posts_used == 0 and not rows:
            return None

        pick = top_actionable(
            rows,
            team_filter={home, away},
            allowed_kinds=self.allowed_kinds,
        )
        if pick is None:
            pick = top_actionable(rows, allowed_kinds=self.allowed_kinds)
            if pick is None or pick.pick_team not in {home, away}:
                return None

        mentions = int((pick.meta or {}).get("mentions") or 0)
        weighted = float((pick.meta or {}).get("weighted_score") or 0.0)
        if mentions < self.min_mentions:
            return None
        if weighted < self.min_weighted_score:
            return None

        odds = _settlement_american_odds(game, pick)
        if odds is not None:
            if self.min_american_odds is not None and odds < self.min_american_odds:
                return None
            if self.max_american_odds is not None and odds > self.max_american_odds:
                return None

        meta = dict(pick.meta or {})
        meta["posts_used"] = posts_used
        meta["consensus_rows"] = len(rows)
        meta["settlement_odds"] = odds
        meta["filter_config"] = self.config.to_dict()
        return StrategyPick(
            pick_team=pick.pick_team,
            market=pick.market,
            label=pick.label,
            line=pick.line,
            confidence=pick.confidence,
            meta=meta,
        )


def make_strategy(config: FilterConfig) -> RedditConsensusParametricStrategy:
    """Factory used by A* search — does not register every node."""
    return RedditConsensusParametricStrategy(config)


__all__ = [
    "CONSENSUS_CACHE_KEY",
    "RedditConsensusParametricStrategy",
    "make_strategy",
]
