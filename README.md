# nflBets

Personal NFL Polymarket research tool. Finds possible mispricings by comparing a fair-odds model to Polymarket books, suggests entries/exits, paper-trades, and backtests. **Not financial advice. No guaranteed profit.**

## reddit_consensus (v2)

Scrapes **r/nflbets** (and optionally **r/sportsbook** with an NFL-only filter) for consensus picks using Scrapling **StealthyFetcher**. See [reddit_consensus/README.md](reddit_consensus/README.md):

```bash
pip install -e ".[reddit]"
python -m playwright install chromium
python -m reddit_consensus scrape --days 14 --no-comments
python -m reddit_consensus scrape --days 14 --subreddit sportsbook --no-comments
```

### Strategy backtests (compare algorithms)

Strategies live under `src/nflbets/strategies/<name>/` — each folder is one rule set, all settled the same way via nflverse odds:

```bash
nflbets strategy list
nflbets strategy compare --season 2025 --stake 10
nflbets strategy run --strategy reddit_spread_only --season 2025
nflbets strategy run --strategy reddit_spread_sentiment --season 2025
```

See [src/nflbets/strategies/README.md](src/nflbets/strategies/README.md).

## Quick start

```bash
cd nflBets
python -m pip install -e .
copy .env.example .env
nflbets doctor
nflbets markets sync
nflbets model sync-games
nflbets model rebuild-elo
nflbets scan
nflbets paper status
nflbets backtest
nflbets dashboard
```

## Pipeline (model-first)

1. Ingest Polymarket NFL markets + order books
2. Build Elo fair win probabilities from ESPN schedule/results
3. Flag +EV edges after fees/spread/liquidity filters
4. Optional Twitter sentiment as confirm/veto only (`TWITTER_ENABLED=true`)
5. Paper trade suggestions; backtest snapshot history
6. Live trading only with explicit env unlock + kill switch off

## CLI map

| Command | Purpose |
| --- | --- |
| `nflbets doctor` | Config + Polymarket connectivity |
| `nflbets markets sync` | Discover NFL markets + snapshot books |
| `nflbets markets list` | Show stored markets |
| `nflbets model predict --home KC --away BUF` | Fair odds for a matchup |
| `nflbets scan` | Ranked trade suggestions |
| `nflbets paper open <signal_id>` | Open paper position |
| `nflbets paper status` | PnL / open book |
| `nflbets backtest` | Replay stored snapshots |
| `nflbets live dry-run <signal_id>` | Simulate live order |
| `nflbets live submit <signal_id>` | Live order (gated) |
| `nflbets dashboard` | Local Streamlit UI |

## Offline / geo-blocked note

If Polymarket APIs are unreachable from your network, run:

```bash
nflbets markets seed-demo
```

`nflbets markets sync` also falls back to demo data automatically when live sync fails.

## Safety

- Live trading defaults **off** (`LIVE_TRADING_ENABLED=false`, `LIVE_KILL_SWITCH=true`)
- Never commit `.env` or private keys
- Jurisdiction and Polymarket eligibility are your responsibility

