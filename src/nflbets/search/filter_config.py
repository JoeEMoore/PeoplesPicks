"""Hashable filter state + one-knob neighbors for A* search."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import combinations
from typing import Iterator

ALL_KINDS: frozenset[str] = frozenset({"ml", "spread", "team_mention"})

# American odds grid: open side (None) + 25-pt steps on [-300, +300].
_ODDS_VALUES: tuple[float, ...] = tuple(float(x) for x in range(-300, 301, 25))
MIN_ODDS_GRID: tuple[float | None, ...] = (None,) + _ODDS_VALUES
MAX_ODDS_GRID: tuple[float | None, ...] = _ODDS_VALUES + (None,)

MENTIONS_GRID: tuple[int, ...] = (0, 1, 2, 3, 5)
WEIGHTED_GRID: tuple[float, ...] = (0.0, 1.0, 1.5, 2.0, 3.0)

# Non-empty subsets of kinds (7 states).
KIND_SUBSETS: tuple[frozenset[str], ...] = tuple(
    frozenset(s)
    for n in range(1, len(ALL_KINDS) + 1)
    for s in combinations(sorted(ALL_KINDS), n)
)


@dataclass(frozen=True)
class FilterConfig:
    """Discrete filter settings for parametric Reddit consensus.

    Start / defaults match raw ``reddit_consensus`` (no odds caps, all kinds,
    strength mins at zero, 7-day lookback).
    """

    min_american_odds: float | None = None
    max_american_odds: float | None = None
    allowed_kinds: frozenset[str] = ALL_KINDS
    min_mentions: int = 0
    min_weighted_score: float = 0.0
    lookback_days: int = 7

    def to_dict(self) -> dict:
        return {
            "min_american_odds": self.min_american_odds,
            "max_american_odds": self.max_american_odds,
            "allowed_kinds": sorted(self.allowed_kinds),
            "min_mentions": self.min_mentions,
            "min_weighted_score": self.min_weighted_score,
            "lookback_days": self.lookback_days,
        }

    @classmethod
    def from_dict(cls, data: dict) -> FilterConfig:
        kinds = data.get("allowed_kinds", ALL_KINDS)
        return cls(
            min_american_odds=data.get("min_american_odds"),
            max_american_odds=data.get("max_american_odds"),
            allowed_kinds=frozenset(kinds),
            min_mentions=int(data.get("min_mentions", 0)),
            min_weighted_score=float(data.get("min_weighted_score", 0.0)),
            lookback_days=int(data.get("lookback_days", 7)),
        )


def complexity(config: FilterConfig) -> int:
    """Fewer active filters → lower complexity (tie-break preference)."""
    score = 0
    if config.min_american_odds is not None:
        score += 1
    if config.max_american_odds is not None:
        score += 1
    if config.allowed_kinds != ALL_KINDS:
        score += 1
    if config.min_mentions > 0:
        score += 1
    if config.min_weighted_score > 0:
        score += 1
    return score


def _adjacent(grid: tuple, value) -> list:
    try:
        i = grid.index(value)
    except ValueError:
        return []
    out = []
    if i > 0:
        out.append(grid[i - 1])
    if i + 1 < len(grid):
        out.append(grid[i + 1])
    return out


def neighbors(config: FilterConfig) -> list[FilterConfig]:
    """Configs that differ by exactly one knob, one grid step."""
    out: list[FilterConfig] = []
    seen: set[FilterConfig] = set()

    def add(cfg: FilterConfig) -> None:
        if cfg == config or cfg in seen:
            return
        # Reject invalid odds band (min > max when both set).
        if (
            cfg.min_american_odds is not None
            and cfg.max_american_odds is not None
            and cfg.min_american_odds > cfg.max_american_odds
        ):
            return
        if not cfg.allowed_kinds:
            return
        seen.add(cfg)
        out.append(cfg)

    for v in _adjacent(MIN_ODDS_GRID, config.min_american_odds):
        add(
            FilterConfig(
                min_american_odds=v,
                max_american_odds=config.max_american_odds,
                allowed_kinds=config.allowed_kinds,
                min_mentions=config.min_mentions,
                min_weighted_score=config.min_weighted_score,
                lookback_days=config.lookback_days,
            )
        )

    for v in _adjacent(MAX_ODDS_GRID, config.max_american_odds):
        add(
            FilterConfig(
                min_american_odds=config.min_american_odds,
                max_american_odds=v,
                allowed_kinds=config.allowed_kinds,
                min_mentions=config.min_mentions,
                min_weighted_score=config.min_weighted_score,
                lookback_days=config.lookback_days,
            )
        )

    for kind in ALL_KINDS:
        if kind in config.allowed_kinds:
            nxt = config.allowed_kinds - {kind}
        else:
            nxt = config.allowed_kinds | {kind}
        add(
            FilterConfig(
                min_american_odds=config.min_american_odds,
                max_american_odds=config.max_american_odds,
                allowed_kinds=nxt,
                min_mentions=config.min_mentions,
                min_weighted_score=config.min_weighted_score,
                lookback_days=config.lookback_days,
            )
        )

    for v in _adjacent(MENTIONS_GRID, config.min_mentions):
        add(
            FilterConfig(
                min_american_odds=config.min_american_odds,
                max_american_odds=config.max_american_odds,
                allowed_kinds=config.allowed_kinds,
                min_mentions=v,
                min_weighted_score=config.min_weighted_score,
                lookback_days=config.lookback_days,
            )
        )

    for v in _adjacent(WEIGHTED_GRID, config.min_weighted_score):
        add(
            FilterConfig(
                min_american_odds=config.min_american_odds,
                max_american_odds=config.max_american_odds,
                allowed_kinds=config.allowed_kinds,
                min_mentions=config.min_mentions,
                min_weighted_score=v,
                lookback_days=config.lookback_days,
            )
        )

    return out


def iter_kind_subsets() -> Iterator[frozenset[str]]:
    yield from KIND_SUBSETS


__all__ = [
    "ALL_KINDS",
    "MIN_ODDS_GRID",
    "MAX_ODDS_GRID",
    "MENTIONS_GRID",
    "WEIGHTED_GRID",
    "KIND_SUBSETS",
    "FilterConfig",
    "complexity",
    "neighbors",
    "iter_kind_subsets",
]
