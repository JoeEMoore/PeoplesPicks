# Strategies

Each subdirectory is **one betting algorithm**. They all plug into the same
backtest harness (`nflbets.backtest.runner`) so you can compare them fairly
on the same games + nflverse settlement.

## A* filter search

Hand-tuned consensus filters (no-big-fav, no-extremes, kind splits) are the
current baseline. A* discovers stronger discrete `FilterConfig` combinations
via the parametric strategy (not every node is registered).

Plan: `docs/plans/astar-filter-search.md`

```bash
# Smoke (shared odds index; requires season post caches under RAW_DIR)
python scripts/astar_reddit_filters.py --budget 100 --compare-baselines

# Full-ish MVP budget + blind 2026 W1–W4 report (after search freezes)
python scripts/astar_reddit_filters.py --budget 300 --compare-baselines --blind-after --markdown
```

Artifacts: `data/processed/search/astar_best.json`, `astar_log.json`.  
Do **not** register `reddit_consensus_astar` until blind metrics look acceptable.

## Layout

```
strategies/
  base.py                 # StrategyPick / Strategy protocol
  registry.py             # @register + get/available
  _reddit_common.py       # shared Reddit post filtering helpers
  reddit_consensus/       # #1 consensus pick (ml > spread > mention)
  reddit_consensus_no_big_fav/  # consensus but skip odds < -150
  reddit_consensus_no_extremes/ # skip odds < -150 and > +150
  reddit_spread_only/     # spreads only
  reddit_spread_sentiment/# spreads + endorse/negate + min score
  reddit_ml_only/         # ML / team mentions only
  closing_favorite/       # nflverse closing ML favorite
  closing_dog/            # nflverse closing ML dog
  home_ml/                # always bet home ML
  closing_home_spread/    # home ATS at closing line
```

## CLI

```bash
nflbets strategy list
nflbets strategy run --strategy reddit_consensus --season 2025
nflbets strategy compare --season 2025 --stake 10
```

Reddit strategies default to the **merged** pool
(`posts_season_2025_nflbets_sportsbook.json` = r/nflbets + NFL-filtered r/sportsbook):

```bash
python scripts/merge_reddit_pool.py   # rebuild merged cache
# or nflbets-only:
nflbets backtest-reddit --season 2025
```

## Add a new strategy

1. Create `src/nflbets/strategies/my_idea/`
2. Add `strategy.py`:

```python
from nflbets.strategies.base import StrategyContext, StrategyPick
from nflbets.strategies.registry import register

@register
class MyIdeaStrategy:
    name = "my_idea"
    description = "Short description of the rule."

    def pick(self, game, ctx: StrategyContext) -> StrategyPick | None:
        # return StrategyPick(...) or None to skip
        ...
```

3. Add `__init__.py` that imports the class.
4. Import the package in `registry._ensure_loaded`.
5. Run `nflbets strategy compare --strategies my_idea,home_ml`.
