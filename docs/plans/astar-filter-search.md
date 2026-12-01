# Plan: A* Filter Search for Strategy Discovery

**Status:** Ready to implement  
**Goal:** Replace hand-tuned Reddit consensus filters with an A* search over filter settings that maximizes multi-season PnL under acceptable risk.  
**Effort:** Medium (~3–5 days MVP, ~1–2 weeks production-ish)  
**Primary owner path for agents:** Follow this doc end-to-end; do not invent a parallel ML pipeline.

## Context (from product slide)

Today strategies are hand-tuned rules (e.g. `reddit_consensus_no_big_fav` with `min_american_odds = -150`).  
Future: treat filter settings as a discrete search space and use A* to find stronger combinations.

| A* concept | Domain mapping |
|---|---|
| Start state | No filters / default consensus (`allowed_kinds` = all, no odds caps, strength mins = 0) |
| Action / neighbor | Tighten or loosen **one** setting (odds floor/ceiling, pick kinds, consensus strength) |
| `g(n)` | How bad this combo looked on **training** seasons (losses + drawdown) |
| `h(n)` | Quick penalty from a **held-out** week/season slice (“still looks risky”) |
| Goal | Solid multi-season PnL + acceptable drawdown + enough bets |

## Non-goals

- Do not replace consensus extraction / scraping.
- Do not train a black-box ML model as the first cut.
- Do not tune on the final marketing holdout (e.g. 2026 W1–W4) used for claims.
- Do not register hundreds of discovered configs in the strategy registry; export the best config + optionally one named strategy.

---

## Current codebase anchors

| Piece | Location | Notes |
|---|---|---|
| Strategy protocol | `src/nflbets/strategies/base.py` | `pick()`, `StrategyResult` has PnL/hit rate, **no drawdown** |
| Odds filters | `reddit_consensus_no_big_fav`, `reddit_consensus_no_extremes` | Class attrs `min_american_odds` / `max_american_odds` |
| Kind filters | `reddit_ml_only`, `reddit_spread_only`, `allowed_kinds` on base | Fixed subclasses today |
| Consensus strength | `_reddit_common` meta `mentions` / `weighted_score`; thresholds mainly on `reddit_spread_sentiment` | Need strength gates on parametric #1-consensus path |
| Backtest runner | `src/nflbets/backtest/runner.py` → `run_strategy_backtest` | Rebuilds `build_odds_index()` every call — cache for search |
| Drawdown helper | `src/nflbets/backtest/harness.py` → `_equity_drawdown` | Reuse / promote; sort trades by kickoff |
| Multi-season script | `scripts/backtest_reddit_consensus_seasons.py` | `completed_seasons()`, post caches, anti-leak notes |
| Holdout scripts | `scripts/holdout_2026_w1_w4.py`, `scripts/compare_holdout_signal.py` | Pattern for holdout eval; **do not use 2026 as search `h` if it is the claim set** |

---

## Design

### 1. `FilterConfig` (hashable state)

Create a frozen dataclass (suggested path: `src/nflbets/search/filter_config.py`):

```python
@dataclass(frozen=True)
class FilterConfig:
    min_american_odds: float | None = None   # None = no floor
    max_american_odds: float | None = None   # None = no ceiling
    allowed_kinds: frozenset[str] = frozenset({"ml", "spread", "team_mention"})
    min_mentions: int = 0
    min_weighted_score: float = 0.0
    lookback_days: int = 7
```

**Start state:** all defaults above (= current `reddit_consensus` behavior).

**Discrete grids (MVP):**
- Odds steps: American odds in 25-point steps on `[-300, +300]` (and `None` for open side).
- `min_mentions`: `{0, 1, 2, 3, 5}`
- `min_weighted_score`: `{0.0, 1.0, 1.5, 2.0, 3.0}`
- `allowed_kinds`: non-empty subsets of `{ml, spread, team_mention}` (7 states)
- Keep `lookback_days = 7` fixed in MVP (search later if needed)

### 2. Parametric strategy

Suggested path: `src/nflbets/strategies/reddit_consensus_parametric/strategy.py`

- Implement `pick()` by composing existing helpers (`relevant_posts_for_game`, `build_consensus`, `top_actionable`, odds settlement checks from no-big-fav / no-extremes).
- After choosing the #1 actionable row, skip if `mentions < min_mentions` or `weighted_score < min_weighted_score`.
- Apply odds min/max when settlement American odds are available.
- Construct via `make_strategy(config: FilterConfig) -> Strategy` (factory). Do **not** require registry registration for every node; optional register one default name for CLI smoke tests.

### 3. Evaluation API

Suggested path: `src/nflbets/search/evaluate.py`

```text
evaluate_config(
  config,
  *,
  train_games_by_season: dict[int, list[dict]],
  train_posts_by_season: dict[int, list],
  holdout_games,
  holdout_posts,
  stake_usd=10.0,
  odds_index=...,          # REQUIRED shared cache
  lambda_dd=...,           # drawdown weight
  min_bets=...,            # reject sparse configs
) -> EvalResult  # g, h, f, train_pnl, holdout_pnl, max_dd, decided, details
```

**Cost definitions (minimize `f = g + h`):**

- Train aggregate: concatenate or sum season results; compute PnL and max drawdown on kickoff-ordered PnL stream.
- `g(n) = -train_pnl + λ * max_drawdown + sparsity_penalty`
  - If `decided < min_bets`, set a large penalty (treat as non-goal / bad node).
- `h(n) = -holdout_pnl` (or `max(0, -holdout_pnl)` + small constant if holdout PnL &lt; 0).
- Prefer **in-sample holdout for search** = last completed training season’s early weeks, **or** one full season held out from train (walk-forward).  
  **Reserve** true forward holdout (e.g. 2026) for final report only — never feed into neighbor acceptance during search.

### 4. Runner performance patch

In `run_strategy_backtest` (`src/nflbets/backtest/runner.py`):

- Add optional `odds_index: dict | None = None`.
- If provided, skip `build_odds_index()`.
- Search must build the index **once** per process.

Optional follow-up (if still slow): memoize consensus rows per `(game_id, lookback_days)` or pre-filter posts per game. Not required for MVP if memoizing `FilterConfig → EvalResult`.

### 5. A* search loop

Suggested path: `src/nflbets/search/astar.py` + CLI `scripts/astar_reddit_filters.py` (or `nflbets search filters`).

```text
open = priority_queue by f = g + h
start = FilterConfig()
came_from / cost_so_far / memo[config] = EvalResult
while open and expansions < budget:
  n = pop best f
  if is_goal(n): record candidate; optionally continue for K better goals
  for neighbor in neighbors(n):  # change exactly one knob by one step
    if neighbor in closed: continue
    eval = memoized evaluate(neighbor)
    push by f
```

**Neighbors:** ±1 odds step on min or max; toggle one kind in/out (keep non-empty); step `min_mentions`; step `min_weighted_score`.

**Stop conditions:**
- Expansion budget (e.g. 200–500)
- No `f` improvement for N expansions
- Goal predicate: `train_pnl >= P`, `max_dd <= D`, `decided >= min_bets`, and holdout not disastrous

**Outputs:**
- Best config JSON under `data/processed/search/astar_best.json`
- Search log (nodes expanded, top-K configs, g/h/f, PnL, DD, bet count)
- Optional markdown summary

### 6. Anti-overfitting (required)

1. Train on `completed_seasons()` minus one held-out season/slice used only for `h`.
2. Final blind check on unused forward data (e.g. 2026 W1–W4) **after** search freezes.
3. Enforce `min_bets` (suggested floor: ~80–100 across train seasons combined, tune sensibly).
4. Prefer simpler configs on ties (fewer active filters / lower complexity count).
5. Report train vs search-holdout vs blind holdout separately; never collapse them.

---

## Implementation phases

### Phase 0 — Prep (½ day)

- [ ] Confirm which seasons are train vs search-holdout vs blind holdout (document in script defaults).
- [ ] Ensure season Reddit post caches exist for those years (`posts_season_{year}_nflbets_sportsbook.json`).
- [ ] Add package `src/nflbets/search/` with `__init__.py`.

### Phase 1 — Parametric strategy + config (1 day)

- [ ] Implement `FilterConfig` (frozen, hashable).
- [ ] Implement parametric strategy + `make_strategy`.
- [ ] Unit tests in `tests/test_strategies.py` (or new `tests/test_filter_config.py`):
  - odds skip behavior matches no-big-fav / no-extremes for equivalent configs
  - kind filtering
  - min_mentions / min_weighted_score skips
  - start config ≈ `reddit_consensus` on a tiny fixture

### Phase 2 — Evaluate + runner cache (1 day)

- [ ] Optional `odds_index` on `run_strategy_backtest`.
- [ ] Promote or wrap `_equity_drawdown` for kickoff-ordered `SettledTrade` lists.
- [ ] `evaluate_config` returning `g`, `h`, metrics.
- [ ] Memo dict keyed by `FilterConfig`.
- [ ] Tests with stubbed/tiny game lists (no Arctic network).

### Phase 3 — A* + CLI (1–2 days)

- [ ] `neighbors(config)`, A* loop, budgets, goal checks.
- [ ] Script/CLI: load seasons, build shared odds index, run search, write artifacts.
- [ ] Smoke run on 1–2 seasons with tiny budget to validate plumbing.
- [ ] Full run on agreed train seasons; write `astar_best.json`.

### Phase 4 — Validation & packaging (1 day)

- [ ] Blind holdout eval of frozen best config.
- [ ] Compare against baselines: `reddit_consensus`, `reddit_consensus_no_big_fav`, `reddit_consensus_no_extremes`.
- [ ] Optionally register a single named strategy (e.g. `reddit_consensus_astar`) **only if** blind holdout is acceptable — otherwise keep config as data artifact.
- [ ] Short note in `src/nflbets/strategies/README.md` linking this plan + how to run search.

---

## Suggested file map

```text
docs/plans/astar-filter-search.md          # this plan
.cursor/rules/astar-filter-search.mdc      # agent discovery pointer

src/nflbets/search/
  __init__.py
  filter_config.py                         # FilterConfig + neighbors()
  evaluate.py                              # g/h metrics + memo helpers
  astar.py                                 # A* loop

src/nflbets/strategies/reddit_consensus_parametric/
  __init__.py
  strategy.py                              # make_strategy(config)

src/nflbets/backtest/runner.py             # optional odds_index arg

scripts/astar_reddit_filters.py            # CLI entry
tests/test_filter_search.py                # unit tests (no network)

data/processed/search/                     # runtime artifacts (gitignored if large)
  astar_best.json
  astar_log.json
```

---

## Acceptance criteria

1. Given cached posts + games, `python scripts/astar_reddit_filters.py --budget 100` completes without refetching Reddit and without rebuilding odds index per node.
2. Start node evaluation matches raw `reddit_consensus` PnL within rounding on the same season fixture.
3. Search emits a best `FilterConfig` plus train / search-holdout metrics.
4. Blind holdout is computed once post-search and reported separately.
5. Baselines still runnable; existing registered strategies unchanged in behavior.
6. Tests cover config neighbors, parametric filters, and evaluate memoization with fixtures.

## Risks & mitigations

| Risk | Mitigation |
|---|---|
| Overfitting small season sample | Walk-forward / reserved blind holdout; min bets; complexity tie-break |
| Slow expansions | Shared odds index; memoize configs; coarse grids; expansion budget |
| Empty / tiny bet sets look “safe” | Hard `min_bets` penalty |
| Leakage via 2026 in `h` | Use earlier slice for `h`; freeze then blind-check 2026 |
| Objective mismatch vs live trading | Parametric strategy must be the same code path you would paper-trade |

## Default hyperparameters (MVP starting point)

```text
λ (drawdown weight)     = 1.0   # g = -pnl + λ * max_dd  (USD units)
min_bets (train total)  = 100
expansion_budget        = 300
stake_usd               = 10
reg_only                = true  # match multi-season script default unless specified
```

Tune only after plumbing works; log every hyperparameter into `astar_log.json`.

## Implementation order for agents

1. Read this plan + `strategies/README.md` + `backtest/runner.py` + `backtest_reddit_consensus_seasons.py`.
2. Implement Phase 1–2 with tests.
3. Implement Phase 3 CLI and a tiny smoke search.
4. Run full search only if caches exist; otherwise document missing seasons and stop.
5. Phase 4 compare + write results; do not silently promote a config to production registry without blind metrics in the report.

## Done definition

MVP is done when a developer (or agent) can discover filters via A*, reproduce the best config from JSON, backtest it with the shared runner, and show train / search-holdout / blind metrics next to the three hand-tuned consensus baselines.
