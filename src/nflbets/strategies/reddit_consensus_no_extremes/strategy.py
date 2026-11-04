"""Reddit consensus skipping both big favorites and big dogs."""

from __future__ import annotations

from typing import Any

from nflbets.strategies.base import StrategyContext, StrategyPick
from nflbets.strategies.reddit_consensus_no_big_fav.strategy import (
    RedditConsensusNoBigFavStrategy,
    _settlement_american_odds,
)
from nflbets.strategies.registry import register


@register
class RedditConsensusNoExtremesStrategy(RedditConsensusNoBigFavStrategy):
    """
    Same as reddit_consensus_no_big_fav, plus skip longshot dogs.

    Keeps picks with closing American odds in [-150, +150] (inclusive).
    """

    name = "reddit_consensus_no_extremes"
    description = (
        "Reddit consensus #1 pick, but skip big favorites (shorter than -150) "
        "and big dogs (longer than +150)."
    )
    min_american_odds: float = -150.0
    max_american_odds: float = 150.0

    def pick(self, game: dict[str, Any], ctx: StrategyContext) -> StrategyPick | None:
        # Parent already drops odds < min_american_odds (-150).
        pick = super().pick(game, ctx)
        if pick is None:
            return None
        odds = _settlement_american_odds(game, pick)
        if odds is not None and odds > self.max_american_odds:
            return None
        meta = dict(pick.meta or {})
        meta["settlement_odds"] = odds
        meta["min_american_odds"] = self.min_american_odds
        meta["max_american_odds"] = self.max_american_odds
        return StrategyPick(
            pick_team=pick.pick_team,
            market=pick.market,
            label=pick.label,
            line=pick.line,
            confidence=pick.confidence,
            meta=meta,
        )


__all__ = ["RedditConsensusNoExtremesStrategy"]
