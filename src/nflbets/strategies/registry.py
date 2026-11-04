from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from nflbets.strategies.base import Strategy

_REGISTRY: dict[str, type] = {}
_LOADED = False


def register(cls: type) -> type:
    """Decorator: @register on a Strategy class with .name."""
    name = getattr(cls, "name", None)
    if not name or not isinstance(name, str):
        raise TypeError(f"{cls!r} must define a string `name`")
    _REGISTRY[name] = cls
    return cls


def available() -> list[str]:
    _ensure_loaded()
    return sorted(_REGISTRY)


def get(name: str) -> Strategy:
    _ensure_loaded()
    if name not in _REGISTRY:
        known = ", ".join(available()) or "(none)"
        raise KeyError(f"Unknown strategy {name!r}. Available: {known}")
    return _REGISTRY[name]()


def load_many(names: list[str]) -> list[Strategy]:
    return [get(n) for n in names]


def _ensure_loaded() -> None:
    global _LOADED
    if _LOADED:
        return
    # Import strategy packages so @register side-effects run.
    from nflbets.strategies import (  # noqa: F401
        closing_dog,
        closing_favorite,
        closing_home_spread,
        home_ml,
        reddit_consensus,
        reddit_consensus_no_big_fav,
        reddit_consensus_no_extremes,
        reddit_ml_only,
        reddit_spread_only,
        reddit_spread_sentiment,
    )

    _LOADED = True
