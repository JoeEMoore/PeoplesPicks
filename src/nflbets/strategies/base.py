from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Protocol


@dataclass(frozen=True)
class StrategyPick:
    """One bet decision for a single game."""

    pick_team: str
    market: str  # ml | spread | team_mention
    label: str
    line: float | None = None
    confidence: float | None = None
    meta: dict[str, Any] = field(default_factory=dict)


@dataclass
class StrategyContext:
    """Shared inputs available to every strategy for a game."""

    posts: list[Any] = field(default_factory=list)
    settings: Any = None
    extras: dict[str, Any] = field(default_factory=dict)


@dataclass
class SettledTrade:
    strategy: str
    game_id: str
    kickoff: str | None
    home_team: str
    away_team: str
    pick_team: str
    pick_label: str
    pick_kind: str
    winner: str | None
    won: bool | None
    entry_price: float | None
    entry_source: str
    stake_usd: float
    pnl_usd: float | None
    notes: str = ""
    meta: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class StrategyResult:
    strategy: str
    trades: list[SettledTrade] = field(default_factory=list)
    skipped_games: int = 0
    stake_usd: float = 10.0
    pricing: str = "nflverse"
    notes: str = ""

    @property
    def decided(self) -> list[SettledTrade]:
        return [t for t in self.trades if t.pnl_usd is not None]

    @property
    def wins(self) -> int:
        return sum(1 for t in self.decided if t.won is True)

    @property
    def losses(self) -> int:
        return sum(1 for t in self.decided if t.won is False)

    @property
    def total_pnl(self) -> float:
        return sum(t.pnl_usd or 0.0 for t in self.decided)

    @property
    def hit_rate(self) -> float | None:
        graded = [t for t in self.trades if t.won is True or t.won is False]
        if not graded:
            return None
        return self.wins / len(graded)

    def to_dict(self) -> dict[str, Any]:
        return {
            "strategy": self.strategy,
            "trades": len(self.trades),
            "decided": len(self.decided),
            "wins": self.wins,
            "losses": self.losses,
            "hit_rate": self.hit_rate,
            "total_pnl_usd": round(self.total_pnl, 4),
            "stake_usd": self.stake_usd,
            "pricing": self.pricing,
            "skipped_games": self.skipped_games,
            "notes": self.notes,
            "trade_rows": [t.to_dict() for t in self.trades],
        }


class Strategy(Protocol):
    """Plug-in contract: one folder implements one strategy."""

    name: str
    description: str

    def pick(self, game: dict[str, Any], ctx: StrategyContext) -> StrategyPick | None:
        """Return a pick for this game, or None to skip."""
        ...
