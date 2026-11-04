from __future__ import annotations

import logging
from pathlib import Path

import typer
from rich.console import Console
from rich.table import Table

from reddit_consensus.config import DEFAULT_DAYS, PROCESSED_DIR, RAW_DIR
from reddit_consensus.consensus import analyze_file, build_consensus, save_consensus
from reddit_consensus.scrape import save_posts, scrape_subreddit

app = typer.Typer(help="Scrape Reddit betting subs and rank consensus picks.")
console = Console()


@app.callback()
def setup(verbose: bool = typer.Option(False, "--verbose", "-v")) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
    )


@app.command("scrape")
def scrape_cmd(
    days: int = typer.Option(DEFAULT_DAYS, help="Lookback window in days"),
    no_comments: bool = typer.Option(False, help="Skip comment harvesting"),
    scrolls: int = typer.Option(
        0,
        "--scrolls",
        help="Deprecated/ignored: Reddit /new/ scroll corrupts the feed; pagination uses after=",
    ),
    subreddit: str = typer.Option(
        "nflbets",
        "--subreddit",
        "-s",
        help="Subreddit to scrape (e.g. nflbets, sportsbook)",
    ),
    nfl_only: bool | None = typer.Option(
        None,
        "--nfl-only/--all-sports",
        help="Filter to NFL-looking posts (default: on for non-nflbets subs)",
    ),
) -> None:
    """Fetch posts for the last N days and compute consensus."""
    posts, meta = scrape_subreddit(
        days=days,
        include_comments=not no_comments,
        max_scrolls=scrolls,
        subreddit=subreddit,
        nfl_only=nfl_only,
    )
    raw_path = save_posts(posts, meta, days=days)
    rows = build_consensus(posts)
    json_path, csv_path = save_consensus(rows, days=days, meta=meta)
    _print_summary(meta, rows)
    console.print(f"Raw posts: {raw_path}")
    console.print(f"Consensus JSON: {json_path}")
    console.print(f"Consensus CSV: {csv_path}")


@app.command("consensus")
def consensus_cmd(
    input: Path = typer.Option(
        None,
        "--input",
        "-i",
        help="Raw posts JSON (default: latest posts_{days}d.json)",
    ),
    days: int = typer.Option(DEFAULT_DAYS, help="Used for default input/output names"),
) -> None:
    """Recompute consensus from a saved scrape."""
    path = input or (RAW_DIR / f"posts_{days}d.json")
    if not path.exists():
        raise typer.BadParameter(f"Input not found: {path}")
    rows, meta = analyze_file(path, days=days)
    json_path, csv_path = save_consensus(rows, days=days, meta=meta)
    _print_summary(meta, rows)
    console.print(f"Consensus JSON: {json_path}")
    console.print(f"Consensus CSV: {csv_path}")


def _print_summary(meta: dict, rows: list) -> None:
    console.print(
        f"Posts={meta.get('post_count', '?')} "
        f"(html={meta.get('scrapling_html_count', 0)}, "
        f"rss={meta.get('scrapling_rss_count', 0)}, "
        f"json={meta.get('scrapling_json_count', 0)}, "
        f"archive={meta.get('archive_count', 0)})"
    )
    sources = meta.get("sources") or []
    if sources:
        console.print(f"Sources: {', '.join(sources)}")

    table = Table(title="Top consensus picks")
    table.add_column("Rank")
    table.add_column("Pick")
    table.add_column("Kind")
    table.add_column("Mentions")
    table.add_column("Weight")
    for i, row in enumerate(rows[:25], start=1):
        table.add_row(
            str(i),
            row.label,
            row.kind,
            str(row.mentions),
            f"{row.weighted_score:.1f}",
        )
    console.print(table)
    if not rows:
        console.print(
            "[yellow]No picks extracted. Try --verbose scrape or widen --days.[/yellow]"
        )


@app.command("backtest")
def backtest_cmd(
    input: Path = typer.Option(
        None,
        "--input",
        "-i",
        help="Raw posts JSON (default: posts_{days}d.json)",
    ),
    days: int = typer.Option(DEFAULT_DAYS, help="Lookback window"),
    stake: float = typer.Option(10.0, help="USD stake per game"),
    legacy_pricing: bool = typer.Option(False, "--legacy-pricing", help="Flat $0.50 binary"),
) -> None:
    """Backtest #1 consensus pick per finished game (nflverse ML/spread odds)."""
    from nflbets.backtest.reddit_poly import run_reddit_poly_backtest, write_reddit_poly_report
    from reddit_consensus.scrape import load_posts

    path = input or (RAW_DIR / f"posts_{days}d.json")
    if not path.exists():
        raise typer.BadParameter(f"Input not found: {path}")
    posts, meta = load_posts(path)
    console.print(f"Loaded {len(posts)} posts")
    result = run_reddit_poly_backtest(
        posts,
        days=days,
        stake_usd=stake,
        use_nflverse=not legacy_pricing,
    )
    out = write_reddit_poly_report(result, out_dir=PROCESSED_DIR)
    s = result.to_dict()
    console.print(
        f"Decided={s['decided']} W={s['wins']} L={s['losses']} "
        f"hit_rate={s['hit_rate']} pnl=${s['total_pnl_usd']}"
    )
    if s.get("notes"):
        console.print(f"[yellow]{s['notes']}[/yellow]")
    table = Table(title="Top-1 reddit pick → nflverse odds")
    table.add_column("Game")
    table.add_column("Pick")
    table.add_column("Winner")
    table.add_column("Result")
    table.add_column("Odds")
    table.add_column("PnL")
    for t in result.trades:
        table.add_row(
            f"{t.away_team}@{t.home_team}",
            t.pick_label,
            t.winner or "",
            "WIN" if t.won else ("LOSS" if t.won is False else "PUSH"),
            str(t.entry_price) if t.entry_price is not None else t.entry_source,
            f"{t.pnl_usd:+.2f}" if t.pnl_usd is not None else "",
        )
    console.print(table)
    console.print(f"Report: {out}")


def main() -> None:
    app()


if __name__ == "__main__":
    main()
