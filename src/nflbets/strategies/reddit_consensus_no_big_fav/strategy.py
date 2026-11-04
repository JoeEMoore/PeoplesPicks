"""Reddit consensus, but skip chalky favorites (poor upside)."""

from __future__ import annotations

from typing import Any

from nflbets.strategies.base import StrategyContext, StrategyPick
from nflbets.strategies.reddit_consensus.strategy import RedditConsensusStrategy
from nflbets.strategies.registry import register


def _settlement_american_odds(game: dict[str, Any], pick: StrategyPick) -> float | None:
    """Odds the harness will use to settle this pick (nflverse closing)."""
    nv = game.get("nflverse") or {}
    home, away = game["home_team"], game["away_team"]
    if pick.market == "spread":
        raw = nv.get("home_spread_odds") if pick.pick_team == home else nv.get("away_spread_odds")
    else:
        # ml + team_mention settle as moneyline
        raw = nv.get("home_moneyline") if pick.pick_team == home else nv.get("away_moneyline")
    if raw is None:
        return None
    try:
        return float(raw)
    except (TypeError, ValueError):
        return None


@register
class RedditConsensusNoBigFavStrategy(RedditConsensusStrategy):
    """
    Same as reddit_consensus, but skip when closing American odds are too short.

    Default cutoff: odds < -150 (big favorite / tiny payout).
    """

    name = "reddit_consensus_no_big_fav"
    description = (
        "Reddit consensus #1 pick, but skip if closing American odds are "
        "shorter than -150 (big favorites)."
    )
    # Skip when odds < this threshold (more negative = bigger favorite).
    min_american_odds: float = -150.0

    def pick(self, game: dict[str, Any], ctx: StrategyContext) -> StrategyPick | None:
        pick = super().pick(game, ctx)
        if pick is None:
            return None
        odds = _settlement_american_odds(game, pick)
        if odds is not None and odds < self.min_american_odds:
            return None
        meta = dict(pick.meta or {})
        meta["settlement_odds"] = odds
        meta["min_american_odds"] = self.min_american_odds
        return StrategyPick(
            pick_team=pick.pick_team,
            market=pick.market,
            label=pick.label,
            line=pick.line,
            confidence=pick.confidence,
            meta=meta,
        )


__all__ = ["RedditConsensusNoBigFavStrategy", "_settlement_american_odds"]
