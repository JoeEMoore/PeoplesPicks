# A* Reddit filter search summary

- Run at: `2026-12-01T20:13:36.003812+00:00`
- Train seasons: `[2021, 2022, 2023, 2024]`
- Search holdout season: `2025`
- Expansions: `100`
- Evaluations: `530`

## Best config

```json
{
  "min_american_odds": -200.0,
  "max_american_odds": 250.0,
  "allowed_kinds": [
    "ml"
  ],
  "min_mentions": 0,
  "min_weighted_score": 0.0,
  "lookback_days": 7
}
```

- train_pnl: `28.533592792360245`
- search_holdout_pnl: `44.470975362294915`
- max_dd: `123.7725448322258`
- decided: `115`
- f/g/h: `50.76797667757064` / `95.23895203986555` / `-44.470975362294915`

## Blind holdout (2026 W1–W4) — not used in search

```json
{
  "window": "2026_w1_w4",
  "note": "Computed once post-search; never used inside neighbor acceptance or h",
  "astar_best": {
    "decided": 9,
    "wins": 3,
    "losses": 6,
    "hit_rate": 0.3333333333333333,
    "pnl": -40.03490990990991,
    "skipped": 55
  },
  "baselines": {
    "reddit_consensus": {
      "decided": 63,
      "wins": 28,
      "losses": 35,
      "hit_rate": 0.4444444444444444,
      "pnl": -141.62868081399074,
      "skipped": 1
    },
    "reddit_consensus_no_big_fav": {
      "decided": 43,
      "wins": 17,
      "losses": 26,
      "hit_rate": 0.3953488372093023,
      "pnl": -97.50588225275035,
      "skipped": 21
    },
    "reddit_consensus_no_extremes": {
      "decided": 35,
      "wins": 16,
      "losses": 19,
      "hit_rate": 0.45714285714285713,
      "pnl": -45.50588225275035,
      "skipped": 29
    }
  }
}
```

## Baselines (search-holdout season)

```json
{
  "reddit_consensus": {
    "decided": 270,
    "wins": 148,
    "losses": 120,
    "hit_rate": 0.5522388059701493,
    "pnl": 33.96055175636506,
    "skipped": 2
  },
  "reddit_consensus_no_big_fav": {
    "decided": 196,
    "wins": 100,
    "losses": 94,
    "hit_rate": 0.5154639175257731,
    "pnl": 144.3860478884067,
    "skipped": 76
  },
  "reddit_consensus_no_extremes": {
    "decided": 166,
    "wins": 88,
    "losses": 76,
    "hit_rate": 0.5365853658536586,
    "pnl": 56.6860478884067,
    "skipped": 106
  },
  "astar_best_parametric": {
    "decided": 31,
    "wins": 17,
    "losses": 14,
    "hit_rate": 0.5483870967741935,
    "pnl": 44.470975362294915,
    "skipped": 241
  }
}
```
