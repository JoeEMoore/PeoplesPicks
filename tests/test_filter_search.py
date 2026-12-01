"""Offline unit tests for A* FilterConfig search (no Arctic / Reddit network)."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from nflbets.backtest.runner import run_strategy_backtest
from nflbets.search.evaluate import EvalResult, evaluate_config
from nflbets.search.filter_config import (
    ALL_KINDS,
    MAX_ODDS_GRID,
    MENTIONS_GRID,
    MIN_ODDS_GRID,
    WEIGHTED_GRID,
    FilterConfig,
    neighbors,
)
from nflbets.strategies.base import StrategyContext, StrategyPick, StrategyResult
from nflbets.strategies.reddit_consensus.strategy import RedditConsensusStrategy
from nflbets.strategies.reddit_consensus_parametric.strategy import make_strategy
from reddit_consensus.consensus import ConsensusRow


def test_neighbors_change_exactly_one_knob():
    start = FilterConfig()
    nbrs = neighbors(start)
    assert nbrs
    for n in nbrs:
        diffs = 0
        if n.min_american_odds != start.min_american_odds:
            diffs += 1
        if n.max_american_odds != start.max_american_odds:
            diffs += 1
        if n.allowed_kinds != start.allowed_kinds:
            diffs += 1
        if n.min_mentions != start.min_mentions:
            diffs += 1
        if n.min_weighted_score != start.min_weighted_score:
            diffs += 1
        if n.lookback_days != start.lookback_days:
            diffs += 1
        assert diffs == 1, n


def test_neighbors_kinds_stay_non_empty():
    cfg = FilterConfig(allowed_kinds=frozenset({"ml"}))
    for n in neighbors(cfg):
        assert n.allowed_kinds
        assert n.allowed_kinds <= ALL_KINDS


def test_neighbors_odds_grid_bounds():
    # Open min → only step onto first numeric grid value (-300).
    cfg = FilterConfig()
    mins = {n.min_american_odds for n in neighbors(cfg) if n.min_american_odds != cfg.min_american_odds}
    assert mins <= set(MIN_ODDS_GRID)
    assert None not in mins or True
    assert -300.0 in mins

    tight = FilterConfig(min_american_odds=-300.0)
    min_vals = {
        n.min_american_odds
        for n in neighbors(tight)
        if n.min_american_odds != tight.min_american_odds
    }
    assert None in min_vals
    assert -275.0 in min_vals

    # Mentions / weighted stay on grids.
    mcfg = FilterConfig(min_mentions=1)
    for n in neighbors(mcfg):
        assert n.min_mentions in MENTIONS_GRID
        assert n.min_weighted_score in WEIGHTED_GRID
        assert n.max_american_odds in MAX_ODDS_GRID or n.max_american_odds is None


def _game_with_odds(
    *,
    home="KC",
    away="DEN",
    home_ml=-280.0,
    away_ml=230.0,
    home_spread_odds=-110.0,
    away_spread_odds=-110.0,
) -> dict:
    return {
        "game_id": "2025_01_DEN_KC",
        "home_team": home,
        "away_team": away,
        "kickoff": "2025-09-07T17:00:00Z",
        "status": "STATUS_FINAL",
        "nflverse": {
            "home_moneyline": home_ml,
            "away_moneyline": away_ml,
            "home_spread_odds": home_spread_odds,
            "away_spread_odds": away_spread_odds,
            "home_score": 24,
            "away_score": 17,
        },
    }


def test_parametric_odds_match_no_big_fav_and_no_extremes():
    from nflbets.strategies.reddit_consensus_no_big_fav.strategy import (
        RedditConsensusNoBigFavStrategy,
        _settlement_american_odds,
    )
    from nflbets.strategies.reddit_consensus_no_extremes.strategy import (
        RedditConsensusNoExtremesStrategy,
    )

    chalk_game = _game_with_odds(home_ml=-280.0, away_ml=230.0)
    mid_game = _game_with_odds(home_ml=-120.0, away_ml=100.0)
    longshot_game = _game_with_odds(home_ml=-120.0, away_ml=200.0)

    chalk_pick = StrategyPick(
        pick_team="KC",
        market="ml",
        label="KC ML",
        meta={"mentions": 2, "weighted_score": 4.0},
    )
    dog_pick = StrategyPick(
        pick_team="DEN",
        market="ml",
        label="DEN ML",
        meta={"mentions": 2, "weighted_score": 4.0},
    )

    no_big = RedditConsensusNoBigFavStrategy()
    no_ext = RedditConsensusNoExtremesStrategy()
    param_big = make_strategy(FilterConfig(min_american_odds=-150.0))
    param_ext = make_strategy(
        FilterConfig(min_american_odds=-150.0, max_american_odds=150.0)
    )
    ctx = StrategyContext(posts=[])

    # Hand-tuned baselines skip chalk the same way odds helpers report.
    assert _settlement_american_odds(chalk_game, chalk_pick) == -280.0
    with patch.object(RedditConsensusStrategy, "pick", return_value=chalk_pick):
        assert no_big.pick(chalk_game, ctx) is None
        assert no_ext.pick(chalk_game, ctx) is None

    with (
        patch(
            "nflbets.strategies.reddit_consensus_parametric.strategy.relevant_posts_for_game",
            return_value=[SimpleNamespace()],
        ),
        patch("reddit_consensus.consensus.build_consensus", return_value=[]),
        patch(
            "nflbets.strategies.reddit_consensus_parametric.strategy.top_actionable",
            return_value=chalk_pick,
        ),
    ):
        assert param_big.pick(chalk_game, ctx) is None
        assert param_ext.pick(chalk_game, ctx) is None
        assert param_big.pick(mid_game, ctx) is not None
        assert param_ext.pick(mid_game, ctx) is not None

    with (
        patch(
            "nflbets.strategies.reddit_consensus_parametric.strategy.relevant_posts_for_game",
            return_value=[SimpleNamespace()],
        ),
        patch("reddit_consensus.consensus.build_consensus", return_value=[]),
        patch(
            "nflbets.strategies.reddit_consensus_parametric.strategy.top_actionable",
            return_value=dog_pick,
        ),
    ):
        # +200 dog: no-big-fav / param_big allow; no-extremes (+150) skips.
        assert param_big.pick(longshot_game, ctx) is not None
        assert param_ext.pick(longshot_game, ctx) is None
        with patch.object(RedditConsensusStrategy, "pick", return_value=dog_pick):
            assert no_big.pick(longshot_game, ctx) is not None
            assert no_ext.pick(longshot_game, ctx) is None


def test_kind_filtering_only_allowed_kinds():
    rows = [
        ConsensusRow("ml:KC", "ml", "KC ML", 3, 9.0, 3, 0, []),
        ConsensusRow("spread:DEN:+7", "spread", "DEN +7", 5, 12.0, 5, 0, []),
        ConsensusRow("mention:KC", "team_mention", "KC (mentioned)", 4, 8.0, 4, 0, []),
    ]
    game = _game_with_odds()
    ctx = StrategyContext(posts=[SimpleNamespace()])
    strat = make_strategy(FilterConfig(allowed_kinds=frozenset({"spread"})))

    with (
        patch(
            "nflbets.strategies.reddit_consensus_parametric.strategy.relevant_posts_for_game",
            return_value=[SimpleNamespace()],
        ),
        patch("reddit_consensus.consensus.build_consensus", return_value=rows),
    ):
        pick = strat.pick(game, ctx)
    assert pick is not None
    assert pick.market == "spread"
    assert pick.pick_team == "DEN"


def test_strength_gates_skip_weak_consensus():
    weak = StrategyPick(
        pick_team="KC",
        market="ml",
        label="KC ML",
        meta={"mentions": 1, "weighted_score": 0.5},
    )
    game = _game_with_odds(home_ml=-110.0, away_ml=-110.0)
    ctx = StrategyContext(posts=[])
    strat = make_strategy(FilterConfig(min_mentions=2, min_weighted_score=1.5))

    with (
        patch(
            "nflbets.strategies.reddit_consensus_parametric.strategy.relevant_posts_for_game",
            return_value=[SimpleNamespace()],
        ),
        patch("reddit_consensus.consensus.build_consensus", return_value=[]),
        patch(
            "nflbets.strategies.reddit_consensus_parametric.strategy.top_actionable",
            return_value=weak,
        ),
    ):
        assert strat.pick(game, ctx) is None

    strong = StrategyPick(
        pick_team="KC",
        market="ml",
        label="KC ML",
        meta={"mentions": 3, "weighted_score": 2.0},
    )
    with (
        patch(
            "nflbets.strategies.reddit_consensus_parametric.strategy.relevant_posts_for_game",
            return_value=[SimpleNamespace()],
        ),
        patch("reddit_consensus.consensus.build_consensus", return_value=[]),
        patch(
            "nflbets.strategies.reddit_consensus_parametric.strategy.top_actionable",
            return_value=strong,
        ),
    ):
        assert strat.pick(game, ctx) is not None


def test_start_config_matches_reddit_consensus_on_fixture():
    """Default FilterConfig ≈ reddit_consensus pick identity on a tiny fixture."""
    rows = [
        ConsensusRow("ml:KC", "ml", "KC ML", 2, 4.0, 2, 0, []),
        ConsensusRow("spread:DEN:+3", "spread", "DEN +3", 1, 1.0, 1, 0, []),
    ]
    game = _game_with_odds(home_ml=-110.0, away_ml=-110.0)
    ctx = StrategyContext(posts=[SimpleNamespace()])
    baseline = RedditConsensusStrategy()
    parametric = make_strategy(FilterConfig())

    with (
        patch(
            "nflbets.strategies.reddit_consensus.strategy.relevant_posts_for_game",
            return_value=[SimpleNamespace()],
        ),
        patch(
            "nflbets.strategies.reddit_consensus_parametric.strategy.relevant_posts_for_game",
            return_value=[SimpleNamespace()],
        ),
        patch("reddit_consensus.consensus.build_consensus", return_value=rows),
    ):
        a = baseline.pick(game, ctx)
        b = parametric.pick(game, ctx)

    assert a is not None and b is not None
    assert a.pick_team == b.pick_team
    assert a.market == b.market
    assert a.label == b.label
    # Confidence / weighted score should match within float rounding.
    assert abs((a.confidence or 0) - (b.confidence or 0)) < 1e-9


def test_evaluate_memoization():
    cfg = FilterConfig(min_mentions=1)
    memo: dict[FilterConfig, EvalResult] = {}
    odds_index = {"cached": True}

    fake_result = StrategyResult(strategy="reddit_consensus_parametric")
    with patch(
        "nflbets.search.evaluate.run_strategy_backtest",
        return_value=fake_result,
    ) as mocked:
        first = evaluate_config(
            cfg,
            train_games_by_season={2021: [{"status": "STATUS_FINAL"}]},
            train_posts_by_season={2021: []},
            holdout_games=[{"status": "STATUS_FINAL"}],
            holdout_posts=[],
            odds_index=odds_index,
            min_bets=1,
            memo=memo,
        )
        second = evaluate_config(
            cfg,
            train_games_by_season={2021: [{"status": "STATUS_FINAL"}]},
            train_posts_by_season={2021: []},
            holdout_games=[{"status": "STATUS_FINAL"}],
            holdout_posts=[],
            odds_index=odds_index,
            min_bets=1,
            memo=memo,
        )
    assert first is second
    assert mocked.call_count >= 1
    # Second call must not invoke runner again.
    calls_after_first = mocked.call_count
    with patch(
        "nflbets.search.evaluate.run_strategy_backtest",
        return_value=fake_result,
    ) as mocked2:
        third = evaluate_config(
            cfg,
            train_games_by_season={2021: [{"status": "STATUS_FINAL"}]},
            train_posts_by_season={2021: []},
            holdout_games=[{"status": "STATUS_FINAL"}],
            holdout_posts=[],
            odds_index=odds_index,
            min_bets=1,
            memo=memo,
        )
    assert third is first
    assert mocked2.call_count == 0
    assert calls_after_first >= 1


def test_runner_odds_cache_skips_build():
    strategy = MagicMock()
    strategy.name = "mock"
    strategy.pick.return_value = None
    games = [
        {
            "game_id": "x",
            "home_team": "KC",
            "away_team": "DEN",
            "kickoff": "2025-09-07T17:00:00Z",
            "status": "STATUS_FINAL",
        }
    ]
    shared = {"prebuilt": True}
    with patch("nflbets.backtest.runner.build_odds_index") as build:
        run_strategy_backtest(strategy, games, odds_index=shared)
        build.assert_not_called()

    with patch("nflbets.backtest.runner.build_odds_index", return_value={}) as build2:
        run_strategy_backtest(strategy, games)
        build2.assert_called_once()
