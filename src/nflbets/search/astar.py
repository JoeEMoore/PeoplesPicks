"""A* search over FilterConfig neighbors (minimize f = g + h)."""

from __future__ import annotations

import heapq
import logging
from dataclasses import dataclass, field
from typing import Any, Callable

from nflbets.search.evaluate import EvalResult, evaluate_config
from nflbets.search.filter_config import FilterConfig, complexity, neighbors

logger = logging.getLogger(__name__)


@dataclass(order=True)
class _OpenNode:
    f: float
    complexity: int
    seq: int
    config: FilterConfig = field(compare=False)


@dataclass
class AStarResult:
    best: EvalResult | None
    goals: list[EvalResult]
    expansions: int
    evaluations: int
    memo_hits: int
    log: list[dict[str, Any]]
    hyperparameters: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "best": self.best.to_dict() if self.best else None,
            "goals": [g.to_dict() for g in self.goals],
            "expansions": self.expansions,
            "evaluations": self.evaluations,
            "memo_hits": self.memo_hits,
            "log": self.log,
            "hyperparameters": self.hyperparameters,
        }


def default_is_goal(
    ev: EvalResult,
    *,
    min_train_pnl: float = 0.0,
    max_dd: float = 500.0,
    min_bets: int = 100,
    max_holdout_loss: float = 200.0,
) -> bool:
    """Goal: enough bets, non-negative train PnL, capped DD, holdout not disastrous."""
    if ev.decided < min_bets:
        return False
    if ev.train_pnl < min_train_pnl:
        return False
    if ev.max_dd > max_dd:
        return False
    if ev.holdout_pnl < -max_holdout_loss:
        return False
    return True


def run_astar(
    *,
    train_games_by_season: dict[int, list[dict]],
    train_posts_by_season: dict[int, list],
    holdout_games: list[dict] | dict[int, list[dict]],
    holdout_posts: list | dict[int, list],
    odds_index: dict,
    start: FilterConfig | None = None,
    budget: int = 300,
    lambda_dd: float = 1.0,
    min_bets: int = 100,
    stake_usd: float = 10.0,
    plateau_patience: int = 50,
    top_k: int = 10,
    is_goal: Callable[[EvalResult], bool] | None = None,
) -> AStarResult:
    """Expand FilterConfig neighbors by ascending ``f`` until budget / plateau."""
    start = start or FilterConfig()
    goal_fn = is_goal or (
        lambda ev: default_is_goal(ev, min_bets=min_bets)
    )
    memo: dict[FilterConfig, EvalResult] = {}
    # Shared consensus-row memo across nodes (lookback fixed in MVP).
    consensus_cache: dict[Any, Any] = {}
    closed: set[FilterConfig] = set()
    open_heap: list[_OpenNode] = []
    seq = 0
    expansions = 0
    evaluations = 0
    memo_hits = 0
    best_f = float("inf")
    best_ev: EvalResult | None = None
    goals: list[EvalResult] = []
    search_log: list[dict[str, Any]] = []
    plateau = 0

    hyperparameters = {
        "budget": budget,
        "lambda_dd": lambda_dd,
        "min_bets": min_bets,
        "stake_usd": stake_usd,
        "plateau_patience": plateau_patience,
        "top_k": top_k,
        "h_definition": "-holdout_pnl",
        "g_definition": "-train_pnl + lambda_dd * max_dd + sparsity_penalty",
        "train_seasons": sorted(train_games_by_season),
        "start": start.to_dict(),
        "consensus_row_cache": True,
    }

    def eval_one(cfg: FilterConfig) -> EvalResult:
        nonlocal evaluations, memo_hits
        before = len(memo)
        ev = evaluate_config(
            cfg,
            train_games_by_season=train_games_by_season,
            train_posts_by_season=train_posts_by_season,
            holdout_games=holdout_games,
            holdout_posts=holdout_posts,
            odds_index=odds_index,
            stake_usd=stake_usd,
            lambda_dd=lambda_dd,
            min_bets=min_bets,
            memo=memo,
            consensus_cache=consensus_cache,
        )
        if len(memo) == before:
            memo_hits += 1
        else:
            evaluations += 1
        return ev

    start_ev = eval_one(start)
    heapq.heappush(
        open_heap,
        _OpenNode(f=start_ev.f, complexity=complexity(start), seq=seq, config=start),
    )
    seq += 1
    best_ev = start_ev
    best_f = start_ev.f
    search_log.append(
        {
            "event": "start",
            "f": start_ev.f,
            "g": start_ev.g,
            "h": start_ev.h,
            "config": start.to_dict(),
            "train_pnl": start_ev.train_pnl,
            "holdout_pnl": start_ev.holdout_pnl,
            "max_dd": start_ev.max_dd,
            "decided": start_ev.decided,
        }
    )

    while open_heap and expansions < budget:
        node = heapq.heappop(open_heap)
        if node.config in closed:
            continue
        closed.add(node.config)
        expansions += 1
        ev = memo[node.config]

        if ev.f + 1e-9 < best_f or (
            abs(ev.f - best_f) < 1e-9
            and best_ev is not None
            and (
                complexity(ev.config) < complexity(best_ev.config)
                or (
                    complexity(ev.config) == complexity(best_ev.config)
                    and ev.train_pnl > best_ev.train_pnl
                )
            )
        ):
            if ev.f + 1e-9 < best_f:
                plateau = 0
            best_f = min(best_f, ev.f)
            best_ev = ev
        else:
            plateau += 1

        search_log.append(
            {
                "event": "expand",
                "expansion": expansions,
                "f": ev.f,
                "g": ev.g,
                "h": ev.h,
                "config": ev.config.to_dict(),
                "train_pnl": ev.train_pnl,
                "holdout_pnl": ev.holdout_pnl,
                "max_dd": ev.max_dd,
                "decided": ev.decided,
                "is_goal": goal_fn(ev),
            }
        )
        if expansions == 1 or expansions % 10 == 0:
            logger.info(
                "A* expansion %s/%s f=%.2f train_pnl=%+.2f holdout_pnl=%+.2f decided=%s",
                expansions,
                budget,
                ev.f,
                ev.train_pnl,
                ev.holdout_pnl,
                ev.decided,
            )

        if goal_fn(ev):
            goals.append(ev)
            goals.sort(
                key=lambda e: (e.f, complexity(e.config), -e.train_pnl)
            )
            goals = goals[:top_k]

        for nbr in neighbors(node.config):
            if nbr in closed:
                continue
            n_ev = eval_one(nbr)
            heapq.heappush(
                open_heap,
                _OpenNode(
                    f=n_ev.f,
                    complexity=complexity(nbr),
                    seq=seq,
                    config=nbr,
                ),
            )
            seq += 1

        if plateau >= plateau_patience:
            logger.info(
                "A* plateau: no f improvement for %s expansions; stopping",
                plateau_patience,
            )
            search_log.append(
                {
                    "event": "stop",
                    "reason": "plateau",
                    "expansions": expansions,
                    "plateau": plateau,
                }
            )
            break
    else:
        search_log.append(
            {
                "event": "stop",
                "reason": "budget" if expansions >= budget else "open_empty",
                "expansions": expansions,
            }
        )

    # Prefer best goal if any; else best f overall.
    if goals:
        chosen = goals[0]
        if best_ev is None or chosen.f <= best_ev.f + 1e-9:
            best_ev = chosen

    return AStarResult(
        best=best_ev,
        goals=goals,
        expansions=expansions,
        evaluations=evaluations,
        memo_hits=memo_hits,
        log=search_log,
        hyperparameters=hyperparameters,
    )


__all__ = ["AStarResult", "default_is_goal", "run_astar"]
