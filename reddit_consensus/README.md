# reddit_consensus (nflBets v2)

Scrapes **r/nflbets** for the last 14 days and ranks **consensus picks** (most repeated bets across posts and comments).

## Scraping method (Scrapling)

Primary path follows Scrapling docs + [issue #402](https://github.com/D4Vinci/Scrapling/issues/402):

- **Do not rely on** `/r/.../new.json` — Reddit returns **403** for unauthenticated JSON.
- **Do use** `StealthySession` on the HTML feed (`/r/nflbets/new/`) with:
  - `wait_selector="shreddit-post"`
  - `solve_cloudflare=False` (solver hangs when Reddit shows no challenge)
  - one reused browser session across `?after=` pages
  - real **`score`** / **`comment-count`** from `shreddit-post` attributes

Fallbacks (only if HTML yield is thin):

1. Reddit **RSS** via Scrapling/httpx  
2. JSON listing (usually blocked)  
3. [PullPush](https://api.pullpush.io) archive  

> There is no PyPI package named `scrapiphy`. This module uses **[Scrapling](https://github.com/D4Vinci/Scrapling)**.

## Setup

From the repo root:

```bash
pip install -e ".[reddit]"
python -m playwright install chromium
```

## Usage

```bash
# Primary: Stealthy HTML scrape + consensus
python -m reddit_consensus scrape --days 14

# Faster: skip comment enrichment
python -m reddit_consensus scrape --days 14 --no-comments --scrolls 30

# Re-run consensus only on saved raw posts
python -m reddit_consensus consensus --input reddit_consensus/data/raw/posts_14d.json
```

## Output

- `data/raw/posts_{days}d.json` — normalized posts (+ comments when available)
- `data/processed/consensus_{days}d.json` — ranked consensus picks
- `data/processed/consensus_{days}d.csv` — same, spreadsheet-friendly

## Backtest (#1 pick vs Polymarket moneyline)

For each finished NFL game in the window, rebuild consensus from pre-kickoff
r/nflbets posts about that game, take the top moneyline-proxy pick
(`ml` > `spread` > team mention), buy that team on a Polymarket-style binary,
and settle on the ESPN winner.

```bash
python -m reddit_consensus backtest --days 14 --stake 10
# or
nflbets backtest-reddit --posts reddit_consensus/data/raw/posts_14d.json
```

Settlement and P/L use **nflverse** closing moneyline / spread odds (Lee Sharpe
`games.csv`). Legacy flat $0.50: `--legacy-pricing`. Report:
`data/processed/backtest_reddit_poly.json`.
