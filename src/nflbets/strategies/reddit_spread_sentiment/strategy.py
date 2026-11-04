"""Reddit spreads with endorse/negate sentiment + minimum confidence threshold."""

from __future__ import annotations

from typing import Any

from nflbets.strategies._reddit_common import (
    actionable_from_row,
    parse_kick_ts,
    relevant_posts_for_game,
)
from nflbets.strategies._reddit_sentiment import (
    build_sentiment_spread_consensus,
    filter_sentiment_rows,
)
from nflbets.strategies.base import StrategyContext, StrategyPick
from nflbets.strategies.registry import register


@register
class RedditSpreadSentimentStrategy:
    """
    ATS-only Reddit strategy with three sentiment levers:

    1. Only count spread mentions near endorse words (lock, lean, taking, …)
    2. Flip/down-weight negate cues (fade, avoid, trap, …) as negative score
    3. Skip unless endorse hits + net weighted score clear thresholds
    """

    name = "reddit_spread_sentiment"
    description = (
        "r/nflbets spreads only: endorse-window hits, negate flip, "
        "min endorsement + score threshold."
    )
    lookback_days: int = 7
    # Defaults tuned for r/nflbets volume: need real endorse signal, not raw chatter.
    min_endorsements: int = 1
    min_weighted_score: float = 1.5

    def pick(self, game: dict[str, Any], ctx: StrategyContext) -> StrategyPick | None:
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

        rows = build_sentiment_spread_consensus(relevant)
        qualified = filter_sentiment_rows(
            rows,
            min_endorsements=self.min_endorsements,
            min_weighted_score=self.min_weighted_score,
        )
        if not qualified:
            return None

        team_filter = {home, away}
        for row in qualified:
            pick = actionable_from_row(row, allowed_kinds={"spread"})
            if pick is None:
                continue
            if pick.pick_team not in team_filter:
                continue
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
                    "qualified_rows": len(qualified),
                    "endorse_hits": row.endorse_hits,
                    "negate_hits": row.negate_hits,
                    "net_score": row.weighted_score,
                    "min_endorsements": self.min_endorsements,
                    "min_weighted_score": self.min_weighted_score,
                },
            )
        return None


__all__ = ["RedditSpreadSentimentStrategy"]
