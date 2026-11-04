"""Reddit consensus #1 actionable pick (ml > spread > mention)."""

from __future__ import annotations

from typing import Any

from nflbets.strategies._reddit_common import (
    parse_kick_ts,
    relevant_posts_for_game,
    top_actionable,
)
from nflbets.strategies.base import StrategyContext, StrategyPick
from nflbets.strategies.registry import register


@register
class RedditConsensusStrategy:
    name = "reddit_consensus"
    description = (
        "Top r/nflbets consensus pick per game (prefer ML, then spread, "
        "then team mention). Pre-kickoff posts only."
    )
    allowed_kinds: set[str] | None = None
    lookback_days: int = 7

    def pick(self, game: dict[str, Any], ctx: StrategyContext) -> StrategyPick | None:
        from reddit_consensus.consensus import build_consensus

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
            return None
        rows = build_consensus(relevant)
        pick = top_actionable(
            rows,
            team_filter={home, away},
            allowed_kinds=self.allowed_kinds,
        )
        if pick is None:
            pick = top_actionable(rows, allowed_kinds=self.allowed_kinds)
            if pick is None or pick.pick_team not in {home, away}:
                return None
        return StrategyPick(
            pick_team=pick.pick_team,
            market=pick.market,
            label=pick.label,
            line=pick.line,
            confidence=pick.confidence,
            meta={
                **(pick.meta or {}),
                "posts_used": len(relevant),
                "consensus_rows": len(rows),
            },
        )

__all__ = ["RedditConsensusStrategy"]
