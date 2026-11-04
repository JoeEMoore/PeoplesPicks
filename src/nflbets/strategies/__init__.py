"""Pluggable betting strategies for apples-to-apples backtests.

Each subdirectory is one strategy algorithm. Implement `Strategy` in
`strategy.py`, decorate with `@register`, and it shows up in:

  nflbets strategy list
  nflbets strategy run --strategy <name> --season 2025
  nflbets strategy compare --strategies a,b,c --season 2025
"""

from nflbets.strategies.base import SettledTrade, Strategy, StrategyContext, StrategyPick, StrategyResult
from nflbets.strategies.registry import available, get, load_many, register

__all__ = [
    "SettledTrade",
    "Strategy",
    "StrategyContext",
    "StrategyPick",
    "StrategyResult",
    "available",
    "get",
    "load_many",
    "register",
]
