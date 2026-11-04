"""Bet the home team against the closing nflverse spread."""

from __future__ import annotations

from typing import Any

import pandas as pd

from nflbets.strategies.base import StrategyContext, StrategyPick
from nflbets.strategies.registry import register


@register
class ClosingHomeSpreadStrategy:
    name = "closing_home_spread"
    description = (
        "Bet home ATS using nflverse spread_line "
        "(home_line = -spread_line)."
    )

    def pick(self, game: dict[str, Any], ctx: StrategyContext) -> StrategyPick | None:
        nv = game.get("nflverse")
        if not nv:
            return None
        spread = nv.get("spread_line")
        if spread is None or (isinstance(spread, float) and pd.isna(spread)):
            return None
        home = game["home_team"]
        line = -float(spread)
        return StrategyPick(
            pick_team=home,
            market="spread",
            label=f"{home} {line:+g}",
            line=line,
            meta={"spread_line": float(spread)},
        )


__all__ = ["ClosingHomeSpreadStrategy"]
