"""Always bet the home team moneyline."""

from __future__ import annotations

from typing import Any

from nflbets.strategies.base import StrategyContext, StrategyPick
from nflbets.strategies.registry import register


@register
class HomeMlStrategy:
    name = "home_ml"
    description = "Baseline: always bet the home team moneyline."

    def pick(self, game: dict[str, Any], ctx: StrategyContext) -> StrategyPick | None:
        home = game["home_team"]
        return StrategyPick(
            pick_team=home,
            market="ml",
            label=f"{home} ML (home)",
            meta={"rule": "always_home"},
        )


__all__ = ["HomeMlStrategy"]
