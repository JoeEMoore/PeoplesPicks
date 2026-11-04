"""Reddit consensus but only structured spread picks."""

from __future__ import annotations

from nflbets.strategies.reddit_consensus.strategy import RedditConsensusStrategy
from nflbets.strategies.registry import register


@register
class RedditSpreadOnlyStrategy(RedditConsensusStrategy):
    name = "reddit_spread_only"
    description = "Top r/nflbets spread pick only (skip ML / bare team mentions)."
    allowed_kinds = {"spread"}


__all__ = ["RedditSpreadOnlyStrategy"]
