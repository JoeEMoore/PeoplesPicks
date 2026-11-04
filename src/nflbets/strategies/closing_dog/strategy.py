"""Always bet the closing moneyline underdog (nflverse)."""

from __future__ import annotations

from typing import Any

import pandas as pd

from nflbets.strategies.base import StrategyContext, StrategyPick
from nflbets.strategies.registry import register


@register
class ClosingDogStrategy:
    name = "closing_dog"
    description = "Bet the closing moneyline underdog from nflverse odds."

    def pick(self, game: dict[str, Any], ctx: StrategyContext) -> StrategyPick | None:
        nv = game.get("nflverse")
        if not nv:
            return None
        home, away = game["home_team"], game["away_team"]
        hm, am = nv.get("home_moneyline"), nv.get("away_moneyline")
        if hm is None or am is None or (isinstance(hm, float) and pd.isna(hm)) or (
            isinstance(am, float) and pd.isna(am)
        ):
            return None
        hm_f, am_f = float(hm), float(am)
        # Higher American odds = dog.
        if hm_f >= am_f:
            team, odds = home, hm_f
        else:
            team, odds = away, am_f
        return StrategyPick(
            pick_team=team,
            market="ml",
            label=f"{team} ML (closing dog @{odds:g})",
            confidence=abs(odds),
            meta={"home_moneyline": hm_f, "away_moneyline": am_f},
        )


__all__ = ["ClosingDogStrategy"]
