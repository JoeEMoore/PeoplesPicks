from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from nflbets.config import Settings, get_settings
from nflbets.ingest.nflverse_odds import (
    build_odds_index,
    games_as_records,
    lookup_game,
    moneyline_winner,
    settle_pick_nflverse,
)
from nflbets.strategies.base import SettledTrade, Strategy, StrategyContext, StrategyResult

logger = logging.getLogger(__name__)

FINAL_STATUSES = {"STATUS_FINAL", "STATUS_FINAL_OVERTIME"}


def _attach_nflverse(game: dict[str, Any], odds_index: dict) -> dict[str, Any]:
    if game.get("nflverse"):
        return game
    row = lookup_game(
        away=game["away_team"],
        home=game["home_team"],
        gameday=game.get("gameday"),
        kickoff_iso=game.get("kickoff"),
        index=odds_index,
    )
    if row is not None:
        game = dict(game)
        game["nflverse"] = row
    return game


def settle_strategy_pick(
    game: dict[str, Any],
    pick,
    *,
    stake_usd: float,
) -> SettledTrade:
    home, away = game["home_team"], game["away_team"]
    nv = game.get("nflverse")
    winner = None
    if nv and nv.get("home_score") is not None and nv.get("away_score") is not None:
        winner = moneyline_winner(
            int(nv["home_score"]),
            int(nv["away_score"]),
            home=home,
            away=away,
        )

    if nv is None:
        return SettledTrade(
            strategy="",
            game_id=str(game.get("game_id") or ""),
            kickoff=game.get("kickoff"),
            home_team=home,
            away_team=away,
            pick_team=pick.pick_team,
            pick_label=pick.label,
            pick_kind=pick.market,
            winner=winner,
            won=None,
            entry_price=None,
            entry_source="nflverse:missing_game",
            stake_usd=stake_usd,
            pnl_usd=None,
            notes="no nflverse odds row",
            meta=dict(pick.meta or {}),
        )

    won, pnl, odds, entry_source = settle_pick_nflverse(
        nv,
        pick_team=pick.pick_team,
        pick_kind=pick.market,
        pick_line=pick.line,
        home=home,
        away=away,
        stake=stake_usd,
    )
    return SettledTrade(
        strategy="",
        game_id=str(game.get("game_id") or ""),
        kickoff=game.get("kickoff"),
        home_team=home,
        away_team=away,
        pick_team=pick.pick_team,
        pick_label=pick.label,
        pick_kind=pick.market,
        winner=winner,
        won=won,
        entry_price=float(odds) if odds is not None else None,
        entry_source=entry_source,
        stake_usd=stake_usd,
        pnl_usd=pnl,
        notes="",
        meta=dict(pick.meta or {}),
    )


def run_strategy_backtest(
    strategy: Strategy,
    games: list[dict[str, Any]],
    *,
    stake_usd: float = 10.0,
    ctx: StrategyContext | None = None,
    settings: Settings | None = None,
    odds_index: dict | None = None,
) -> StrategyResult:
    """
    Run one strategy over finished games with shared nflverse settlement.

    Strategies only decide the pick; the harness grades P&L the same way.

    If ``odds_index`` is provided (e.g. by A* search), reuse it and skip
    ``build_odds_index()``. Otherwise build a fresh index as before.
    """
    settings = settings or get_settings()
    base_ctx = ctx or StrategyContext(settings=settings)
    if base_ctx.settings is None:
        base_ctx.settings = settings

    if odds_index is None:
        odds_index = build_odds_index()
    result = StrategyResult(
        strategy=strategy.name,
        stake_usd=stake_usd,
        pricing="nflverse",
    )

    finished = [g for g in games if g.get("status") in FINAL_STATUSES]
    for game in finished:
        game = _attach_nflverse(game, odds_index)
        pick = strategy.pick(game, base_ctx)
        if pick is None:
            result.skipped_games += 1
            continue
        trade = settle_strategy_pick(game, pick, stake_usd=stake_usd)
        trade.strategy = strategy.name
        result.trades.append(trade)

    decided = len(result.decided)
    result.notes = (
        f"{strategy.name}: {decided} settled bets, "
        f"{result.skipped_games} skipped, "
        f"W={result.wins} L={result.losses} "
        f"pnl=${result.total_pnl:.2f}"
    )
    return result


def compare_strategies(
    strategies: list[Strategy],
    games: list[dict[str, Any]],
    *,
    stake_usd: float = 10.0,
    ctx: StrategyContext | None = None,
) -> dict[str, StrategyResult]:
    """Run multiple strategies on the same games for comparison."""
    out: dict[str, StrategyResult] = {}
    for strategy in strategies:
        out[strategy.name] = run_strategy_backtest(
            strategy,
            games,
            stake_usd=stake_usd,
            ctx=ctx,
        )
    return out


def write_strategy_report(result: StrategyResult, *, out_dir: Path | None = None) -> Path:
    settings = get_settings()
    out_dir = out_dir or (settings.data_dir / "processed" / "strategies")
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"backtest_{result.strategy}.json"
    path.write_text(json.dumps(result.to_dict(), indent=2), encoding="utf-8")
    return path


def write_compare_report(
    results: dict[str, StrategyResult],
    *,
    out_dir: Path | None = None,
) -> Path:
    settings = get_settings()
    out_dir = out_dir or (settings.data_dir / "processed" / "strategies")
    out_dir.mkdir(parents=True, exist_ok=True)
    payload = {
        "strategies": {
            name: {
                "trades": r.trades.__len__(),
                "decided": len(r.decided),
                "wins": r.wins,
                "losses": r.losses,
                "hit_rate": r.hit_rate,
                "total_pnl_usd": round(r.total_pnl, 4),
                "skipped_games": r.skipped_games,
                "notes": r.notes,
            }
            for name, r in results.items()
        }
    }
    path = out_dir / "compare.json"
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return path


def default_season_games(season: int = 2025) -> list[dict[str, Any]]:
    return games_as_records(season=season)
