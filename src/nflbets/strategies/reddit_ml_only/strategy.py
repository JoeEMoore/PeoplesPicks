"""Reddit consensus ML / team-mention only (no spreads)."""

from __future__ import annotations

from nflbets.strategies.reddit_consensus.strategy import RedditConsensusStrategy
from nflbets.strategies.registry import register


@register
class RedditMlOnlyStrategy(RedditConsensusStrategy):
    name = "reddit_ml_only"
    description = "Top r/nflbets moneyline or team-mention pick (no spreads)."
    allowed_kinds = {"ml", "team_mention"}


__all__ = ["RedditMlOnlyStrategy"]
