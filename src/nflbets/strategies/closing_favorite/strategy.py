"""Always bet the closing moneyline favorite (nflverse)."""

from __future__ import annotations

from typing import Any

import pandas as pd

from nflbets.strategies.base import StrategyContext, StrategyPick
from nflbets.strategies.registry import register


def _closing_favorite(nv: dict[str, Any], *, home: str, away: str) -> StrategyPick | None:
    hm, am = nv.get("home_moneyline"), nv.get("away_moneyline")
    if hm is None or am is None or (isinstance(hm, float) and pd.isna(hm)) or (
        isinstance(am, float) and pd.isna(am)
    ):
        return None
    hm_f, am_f = float(hm), float(am)
    # Lower American odds number = favorite (-200 < -110 < +150).
    if hm_f <= am_f:
        team, odds = home, hm_f
    else:
        team, odds = away, am_f
    return StrategyPick(
        pick_team=team,
        market="ml",
        label=f"{team} ML (closing fav @{odds:g})",
        confidence=abs(odds),
        meta={"home_moneyline": hm_f, "away_moneyline": am_f},
    )


@register
class ClosingFavoriteStrategy:
    name = "closing_favorite"
    description = "Bet the closing moneyline favorite from nflverse odds."

    def pick(self, game: dict[str, Any], ctx: StrategyContext) -> StrategyPick | None:
        nv = game.get("nflverse")
        if not nv:
            return None
        return _closing_favorite(nv, home=game["home_team"], away=game["away_team"])


__all__ = ["ClosingFavoriteStrategy", "_closing_favorite"]
