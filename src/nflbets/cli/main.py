from __future__ import annotations

from pathlib import Path
from typing import Optional

import typer
from rich.console import Console
from rich.table import Table

from nflbets import __version__
from nflbets.config import get_settings
from nflbets.db.schema import init_db
from nflbets.logging_setup import setup_logging

app = typer.Typer(
    name="nflbets",
    help="Personal NFL Polymarket research tool (model-first, paper before live).",
    no_args_is_help=True,
)
markets_app = typer.Typer(help="Polymarket NFL market commands")
model_app = typer.Typer(help="Fair-odds model commands")
paper_app = typer.Typer(help="Paper trading ledger")
live_app = typer.Typer(help="Live trading (disabled by default)")
strategy_app = typer.Typer(help="Pluggable betting strategies (compare / backtest)")
app.add_typer(markets_app, name="markets")
app.add_typer(model_app, name="model")
app.add_typer(paper_app, name="paper")
app.add_typer(live_app, name="live")
app.add_typer(strategy_app, name="strategy")

console = Console()


@app.callback()
def main(
    verbose: bool = typer.Option(False, "--verbose", "-v", help="Debug logging"),
) -> None:
    setup_logging("DEBUG" if verbose else "INFO")


@app.command("doctor")
def doctor() -> None:
    """Check config, DB, and Polymarket connectivity."""
    settings = get_settings()
    init_db(settings.db_path)
    console.print(f"[bold]nflBets[/bold] v{__version__}")
    console.print(f"DB: {settings.db_path.resolve()}")
    console.print(f"Min edge: {settings.min_edge} | Fee buffer: {settings.fee_buffer}")
    console.print(f"Twitter enabled: {settings.twitter_enabled}")
    console.print(
        f"Live trading: enabled={settings.live_trading_enabled} kill_switch={settings.live_kill_switch}"
    )
    from nflbets.ingest.polymarket import PolymarketClient

    ping = PolymarketClient(settings).ping()
    if ping.get("error"):
        console.print(f"[yellow]Polymarket unreachable:[/yellow] {ping['error']}")
        console.print(
            "[yellow]Use `nflbets markets seed-demo` for offline pipeline testing.[/yellow]"
        )
    else:
        console.print(f"Polymarket gamma={ping['gamma_status']} clob={ping['clob_status']}")
        if (ping["gamma_status"] or 500) < 400 and (ping["clob_status"] or 500) < 400:
            console.print("[green]Connectivity OK[/green]")
        else:
            console.print("[yellow]Connectivity degraded[/yellow]")
    console.print("[green]Doctor checks complete[/green]")


@markets_app.command("sync")
def markets_sync(
    no_snapshot: bool = typer.Option(False, help="Skip order book snapshots"),
    fallback_demo: bool = typer.Option(
        True,
        help="Seed demo markets if live Polymarket sync fails",
    ),
) -> None:
    """Discover NFL markets and optionally snapshot books."""
    from nflbets.ingest.demo_data import seed_demo_markets
    from nflbets.ingest.polymarket import sync_nfl_markets

    try:
        result = sync_nfl_markets(snapshot=not no_snapshot)
        console.print(f"Upserted markets={result['markets']} snapshots={result['snapshots']}")
        if result["markets"] == 0 and fallback_demo:
            console.print("[yellow]No markets returned; seeding demo data.[/yellow]")
            demo = seed_demo_markets()
            console.print(f"Demo markets={demo['markets']} snapshots={demo['snapshots']}")
    except Exception as exc:  # noqa: BLE001
        console.print(f"[yellow]Live sync failed:[/yellow] {exc}")
        if not fallback_demo:
            raise typer.Exit(code=1) from exc
        demo = seed_demo_markets()
        console.print(f"Seeded demo markets={demo['markets']} snapshots={demo['snapshots']}")


@markets_app.command("seed-demo")
def markets_seed_demo() -> None:
    """Seed synthetic NFL markets for offline development."""
    from nflbets.ingest.demo_data import seed_demo_markets

    demo = seed_demo_markets()
    console.print(f"Demo markets={demo['markets']} snapshots={demo['snapshots']}")


@markets_app.command("list")
def markets_list() -> None:
    from nflbets.ingest.polymarket import list_stored_markets

    rows = list_stored_markets()
    table = Table(title=f"Stored markets ({len(rows)})")
    table.add_column("Home")
    table.add_column("Away")
    table.add_column("Type")
    table.add_column("Kickoff")
    table.add_column("Question", overflow="fold")
    for r in rows[:50]:
        table.add_row(
            r.get("home_team") or "?",
            r.get("away_team") or "?",
            r.get("market_type") or "",
            str(r.get("game_start_time") or ""),
            (r.get("question") or "")[:80],
        )
    console.print(table)


@markets_app.command("snapshot")
def markets_snapshot(limit: Optional[int] = typer.Option(None, help="Max markets")) -> None:
    from nflbets.ingest.polymarket import snapshot_market_books

    n = snapshot_market_books(limit=limit)
    console.print(f"Saved {n} book snapshots")


@model_app.command("sync-games")
def model_sync_games() -> None:
    from nflbets.ingest.nfl_stats import sync_games_from_espn

    n = sync_games_from_espn()
    console.print(f"Synced {n} ESPN games")


@model_app.command("rebuild-elo")
def model_rebuild_elo() -> None:
    from nflbets.model.fair_odds import rebuild_elos_from_finals

    n = rebuild_elos_from_finals()
    console.print(f"Rebuilt Elo from {n} final games")


@model_app.command("predict")
def model_predict(
    home: str = typer.Option(..., help="Home team abbrev e.g. KC"),
    away: str = typer.Option(..., help="Away team abbrev e.g. BUF"),
) -> None:
    from nflbets.model.fair_odds import persist_prediction, predict_home_win_prob

    pred = predict_home_win_prob(home.upper(), away.upper())
    persist_prediction(pred)
    console.print(
        f"{away.upper()} @ {home.upper()}: p_home={pred['p_home']:.3f} p_away={pred['p_away']:.3f}"
    )
    console.print(pred["features"])


@model_app.command("predict-markets")
def model_predict_markets() -> None:
    from nflbets.model.fair_odds import predict_for_markets

    rows = predict_for_markets()
    console.print(f"Wrote {len(rows)} market predictions")


@app.command("scan")
def scan(
    persist: bool = typer.Option(True, help="Persist signals to DB"),
    sentiment: bool = typer.Option(True, help="Apply Twitter filter when enabled"),
) -> None:
    """Scan for +EV Polymarket edges vs Elo fair odds."""
    from nflbets.signals.edge import persist_signals, scan_edges

    suggestions = scan_edges(apply_sentiment=sentiment)
    if persist and suggestions:
        persist_signals(suggestions)
    table = Table(title=f"Suggestions ({len(suggestions)}) — not guaranteed profit")
    table.add_column("Side")
    table.add_column("Edge")
    table.add_column("Ask")
    table.add_column("Fair")
    table.add_column("Target")
    table.add_column("Stop")
    table.add_column("Matchup")
    table.add_column("Rationale", overflow="fold")
    for s in suggestions[:30]:
        table.add_row(
            s.side,
            f"{s.edge:.3f}",
            f"{s.entry_ask:.3f}",
            f"{s.fair_prob:.3f}",
            f"{s.target_sell:.3f}",
            f"{s.stop_price:.3f}",
            f"{s.away_team}@{s.home_team}",
            s.rationale[:100],
        )
    console.print(table)
    if not suggestions:
        console.print("[yellow]No edges found with current thresholds.[/yellow]")


@paper_app.command("open")
def paper_open(signal_id: int = typer.Argument(..., help="Signal id from scan")) -> None:
    from nflbets.paper.ledger import open_from_latest_signal

    tid = open_from_latest_signal(signal_id)
    console.print(f"Opened paper trade id={tid} from signal {signal_id}")


@paper_app.command("close")
def paper_close(
    trade_id: int,
    price: float = typer.Option(..., help="Exit mark price"),
    reason: str = typer.Option("manual"),
) -> None:
    from nflbets.paper.ledger import close_trade

    close_trade(trade_id, price, reason=reason)
    console.print(f"Closed trade {trade_id} @ {price} ({reason})")


@paper_app.command("status")
def paper_status() -> None:
    from nflbets.paper.ledger import mark_to_market, status_summary

    mtm = mark_to_market()
    summary = status_summary()
    console.print(summary)
    if mtm:
        console.print("Mark-to-market / auto-exits checked:", mtm)


@app.command("sentiment")
def sentiment(
    home: str = typer.Option(..., help="Home team abbrev"),
    away: str = typer.Option(..., help="Away team abbrev"),
) -> None:
    """Secondary Twitter/narrative check (never opens trades alone)."""
    from nflbets.ingest.twitter import score_matchup_sentiment

    settings = get_settings()
    # Force evaluation path even if globally disabled (reports source=disabled/stub/twitter)
    result = score_matchup_sentiment(home.upper(), away.upper(), settings=settings)
    console.print(result)


@app.command("backtest")
def backtest() -> None:
    from nflbets.backtest.harness import run_snapshot_backtest, write_report

    result = run_snapshot_backtest()
    path = write_report(result)
    console.print(result.to_dict())
    console.print(f"Report: {path}")


@app.command("backtest-reddit")
def backtest_reddit(
    posts: Path = typer.Option(
        Path("reddit_consensus/data/raw/posts_14d.json"),
        "--posts",
        "-p",
        help="Raw reddit_consensus posts JSON (ignored when --season is set)",
    ),
    days: int = typer.Option(14, help="ESPN lookback window in days (non-season mode)"),
    season: Optional[int] = typer.Option(
        None,
        help="Full NFL season year to backtest (e.g. 2025 for 2025-26). Fetches Arctic Shift + ESPN.",
    ),
    stake: float = typer.Option(10.0, help="USD stake per top pick"),
    assume_entry: float = typer.Option(
        0.50,
        help="Fallback binary price if --legacy-pricing",
    ),
    legacy_pricing: bool = typer.Option(
        False,
        "--legacy-pricing",
        help="Use flat $0.50 binary instead of nflverse ML/spread odds",
    ),
    refresh_posts: bool = typer.Option(
        False,
        "--refresh-posts",
        help="Re-fetch Reddit archive when running --season",
    ),
    subreddits: str = typer.Option(
        "nflbets",
        "--subreddits",
        help="Comma-separated subs to pull for --season (e.g. nflbets,sportsbook)",
    ),
) -> None:
    """Backtest #1 Reddit consensus pick per game using nflverse closing odds."""
    import json
    from dataclasses import asdict

    from nflbets.backtest.reddit_poly import run_reddit_poly_backtest, write_reddit_poly_report
    from nflbets.backtest.season_data import (
        fetch_arctic_shift_multi,
        fetch_arctic_shift_posts,
        nfl_season_2025_bounds,
    )
    from reddit_consensus.config import RAW_DIR
    from reddit_consensus.scrape import load_posts

    games = None
    post_rows: list = []
    meta: dict = {}

    if season is not None:
        if season != 2025:
            raise typer.BadParameter("Currently only --season 2025 (2025-26) is supported")
        from nflbets.ingest.nflverse_odds import games_as_records

        start, end = nfl_season_2025_bounds()
        games = games_as_records(season=season)
        console.print(f"nflverse games: {len(games)} finished (REG+POST)")
        RAW_DIR.mkdir(parents=True, exist_ok=True)
        subs = [s.strip() for s in subreddits.split(",") if s.strip()]
        if not subs:
            raise typer.BadParameter("--subreddits must list at least one subreddit")
        tag = "_".join(subs) if subs != ["nflbets"] else "nflbets"
        season_raw = (
            RAW_DIR / "posts_season_2025.json"
            if tag == "nflbets"
            else RAW_DIR / f"posts_season_2025_{tag}.json"
        )
        if season_raw.exists() and not refresh_posts:
            post_rows, meta = load_posts(season_raw)
            console.print(f"Loaded cached posts: {season_raw} ({len(post_rows)} posts)")
        else:
            console.print(
                f"Fetching r/{'+'.join(subs)} via Arctic Shift {start} → {end} ..."
            )
            if len(subs) == 1:
                post_rows = fetch_arctic_shift_posts(start=start, end=end, subreddit=subs[0])
                counts = {subs[0]: len(post_rows)}
            else:
                post_rows, counts = fetch_arctic_shift_multi(
                    start=start, end=end, subreddits=subs
                )
            meta = {
                "season": season,
                "start": start.isoformat(),
                "end": end.isoformat(),
                "source": "arctic_shift",
                "subreddits": subs,
                "counts_by_sub": counts,
                "post_count": len(post_rows),
            }
            season_raw.write_text(
                json.dumps({"meta": meta, "posts": [asdict(p) for p in post_rows]}, indent=2),
                encoding="utf-8",
            )
            console.print(f"Saved posts: {season_raw} ({len(post_rows)} posts) {counts}")
    else:
        path = Path(posts)
        if not path.exists():
            raise typer.BadParameter(f"Posts file not found: {path}")
        post_rows, meta = load_posts(path)
        console.print(f"Loaded {len(post_rows)} posts (scraped_at={meta.get('scraped_at', '?')})")

    result = run_reddit_poly_backtest(
        post_rows,
        days=days,
        games=games,
        stake_usd=stake,
        assume_entry=assume_entry,
        use_nflverse=not legacy_pricing,
        nflverse_season=season,
        use_polymarket=False,
    )
    out_name = "backtest_reddit_poly_season_2025.json" if season == 2025 else "backtest_reddit_poly.json"
    from nflbets.config import get_settings

    out = get_settings().data_dir / "processed" / out_name
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result.to_dict(), indent=2), encoding="utf-8")
    # also write under reddit_consensus for convenience
    rc_out = Path("reddit_consensus/data/processed") / out_name
    rc_out.parent.mkdir(parents=True, exist_ok=True)
    rc_out.write_text(out.read_text(encoding="utf-8"), encoding="utf-8")

    summary = result.to_dict()
    console.print(
        f"Decided={summary['decided']} W={summary['wins']} L={summary['losses']} "
        f"hit_rate={summary['hit_rate']} pnl=${summary['total_pnl_usd']} "
        f"(stake=${stake}/game, pricing={summary.get('pricing')})"
    )
    if summary.get("notes"):
        console.print(f"[yellow]{summary['notes']}[/yellow]")
    table = Table(title="Reddit → sportsbook ledger (nflverse)")
    table.add_column("Kickoff")
    table.add_column("Game")
    table.add_column("Pick")
    table.add_column("Winner")
    table.add_column("Result")
    table.add_column("PnL")
    for t in result.trades[:50]:
        if t.won is True:
            result_s = "WIN"
        elif t.won is False:
            result_s = "LOSS"
        elif t.pnl_usd == 0:
            result_s = "PUSH"
        else:
            result_s = "?"
        table.add_row(
            (t.kickoff or "")[:16],
            f"{t.away_team}@{t.home_team}",
            t.pick_label,
            t.winner or "",
            result_s,
            f"{t.pnl_usd:+.2f}" if t.pnl_usd is not None else "",
        )
    if len(result.trades) > 50:
        console.print(f"... {len(result.trades) - 50} more trades in report")
    console.print(table)
    console.print(f"Report: {rc_out}")


@strategy_app.command("list")
def strategy_list() -> None:
    """List registered strategy algorithms."""
    from nflbets.strategies import available, get

    table = Table(title="Betting strategies")
    table.add_column("Name")
    table.add_column("Description")
    for name in available():
        s = get(name)
        table.add_row(s.name, s.description)
    console.print(table)


@strategy_app.command("run")
def strategy_run(
    strategy: str = typer.Option(..., "--strategy", "-s", help="Strategy name (see `strategy list`)"),
    season: int = typer.Option(2025, help="NFL season year"),
    stake: float = typer.Option(10.0, help="USD stake per pick"),
    posts: Path = typer.Option(
        Path("reddit_consensus/data/raw/posts_season_2025_nflbets_sportsbook.json"),
        "--posts",
        "-p",
        help="Reddit posts JSON (needed for reddit_* strategies)",
    ),
) -> None:
    """Backtest one strategy on a full season with nflverse settlement."""
    import json

    from nflbets.backtest.runner import (
        default_season_games,
        run_strategy_backtest,
        write_strategy_report,
    )
    from nflbets.strategies import StrategyContext, get
    from reddit_consensus.scrape import load_posts

    strat = get(strategy)
    games = default_season_games(season)
    post_rows: list = []
    if strategy.startswith("reddit"):
        if not posts.exists():
            raise typer.BadParameter(
                f"Posts file required for {strategy}: {posts} "
                "(run `nflbets backtest-reddit --season 2025` once to cache)"
            )
        post_rows, _ = load_posts(posts)
        console.print(f"Loaded {len(post_rows)} posts for reddit strategies")
    console.print(f"Running {strat.name} on {len(games)} games ...")
    result = run_strategy_backtest(
        strat,
        games,
        stake_usd=stake,
        ctx=StrategyContext(posts=post_rows),
    )
    out = write_strategy_report(result)
    s = result.to_dict()
    console.print(
        f"{strat.name}: decided={s['decided']} W={s['wins']} L={s['losses']} "
        f"hit={s['hit_rate']} pnl=${s['total_pnl_usd']}"
    )
    if s.get("notes"):
        console.print(f"[yellow]{s['notes']}[/yellow]")
    console.print(f"Report: {out}")


@strategy_app.command("compare")
def strategy_compare(
    strategies: str = typer.Option(
        "reddit_consensus,reddit_consensus_no_big_fav,reddit_consensus_no_extremes,reddit_spread_only,reddit_spread_sentiment,reddit_ml_only,closing_favorite,closing_dog,home_ml,closing_home_spread",
        "--strategies",
        help="Comma-separated strategy names",
    ),
    season: int = typer.Option(2025, help="NFL season year"),
    stake: float = typer.Option(10.0, help="USD stake per pick"),
    posts: Path = typer.Option(
        Path("reddit_consensus/data/raw/posts_season_2025_nflbets_sportsbook.json"),
        "--posts",
        "-p",
        help="Reddit posts JSON for reddit_* strategies (merged nflbets+sportsbook NFL)",
    ),
) -> None:
    """Run several strategies on the same games and print a comparison table."""
    from nflbets.backtest.runner import (
        compare_strategies,
        default_season_games,
        write_compare_report,
        write_strategy_report,
    )
    from nflbets.strategies import StrategyContext, load_many
    from reddit_consensus.scrape import load_posts

    names = [n.strip() for n in strategies.split(",") if n.strip()]
    strats = load_many(names)
    games = default_season_games(season)
    post_rows: list = []
    if any(n.startswith("reddit") for n in names):
        if not posts.exists():
            raise typer.BadParameter(f"Posts file required: {posts}")
        post_rows, _ = load_posts(posts)
        console.print(f"Loaded {len(post_rows)} posts")
    console.print(f"Comparing {len(strats)} strategies on {len(games)} games ...")
    results = compare_strategies(
        strats,
        games,
        stake_usd=stake,
        ctx=StrategyContext(posts=post_rows),
    )
    for r in results.values():
        write_strategy_report(r)
    cmp_path = write_compare_report(results)

    table = Table(title=f"Strategy comparison — season {season} @ ${stake}/bet")
    table.add_column("Strategy")
    table.add_column("Bets")
    table.add_column("W-L")
    table.add_column("Hit")
    table.add_column("P&L")
    table.add_column("Skipped")
    # Sort by PnL descending
    ranked = sorted(results.values(), key=lambda r: r.total_pnl, reverse=True)
    for r in ranked:
        hit = f"{r.hit_rate:.1%}" if r.hit_rate is not None else "—"
        table.add_row(
            r.strategy,
            str(len(r.decided)),
            f"{r.wins}-{r.losses}",
            hit,
            f"{r.total_pnl:+.2f}",
            str(r.skipped_games),
        )
    console.print(table)
    console.print(f"Compare report: {cmp_path}")


@app.command("dashboard")
def dashboard() -> None:
    """Launch local Streamlit dashboard."""
    import subprocess
    import sys
    from pathlib import Path

    app_path = Path(__file__).resolve().parents[1] / "dashboard" / "app.py"
    subprocess.run([sys.executable, "-m", "streamlit", "run", str(app_path)], check=False)


@live_app.command("dry-run")
def live_dry_run(signal_id: int) -> None:
    """Simulate a live order from a signal without submitting."""
    from nflbets.db import get_connection
    from nflbets.live.trader import place_limit_order
    from nflbets.signals.edge import TradeSuggestion

    settings = get_settings()
    with get_connection(settings) as conn:
        row = conn.execute("SELECT * FROM signals WHERE id=?", (signal_id,)).fetchone()
        if not row:
            raise typer.BadParameter(f"signal {signal_id} not found")
        suggestion = TradeSuggestion(
            condition_id=row["condition_id"],
            question="",
            token_id=row["token_id"],
            side=row["side"],
            entry_ask=row["entry_ask"],
            fair_prob=row["fair_prob"],
            edge=row["edge"],
            target_sell=row["target_sell"],
            stop_price=row["stop_price"],
            time_stop=row["time_stop"],
            size_cap_usd=row["size_cap_usd"],
            rationale=row["rationale"] or "",
        )
    record = place_limit_order(suggestion, dry_run=True)
    console.print(record)


@live_app.command("submit")
def live_submit(signal_id: int) -> None:
    """Submit a live order — requires LIVE_TRADING_ENABLED=true and LIVE_KILL_SWITCH=false."""
    from nflbets.db import get_connection
    from nflbets.live.trader import LiveTradingDisabled, place_limit_order
    from nflbets.signals.edge import TradeSuggestion

    settings = get_settings()
    with get_connection(settings) as conn:
        row = conn.execute("SELECT * FROM signals WHERE id=?", (signal_id,)).fetchone()
        if not row:
            raise typer.BadParameter(f"signal {signal_id} not found")
        suggestion = TradeSuggestion(
            condition_id=row["condition_id"],
            question="",
            token_id=row["token_id"],
            side=row["side"],
            entry_ask=row["entry_ask"],
            fair_prob=row["fair_prob"],
            edge=row["edge"],
            target_sell=row["target_sell"],
            stop_price=row["stop_price"],
            time_stop=row["time_stop"],
            size_cap_usd=row["size_cap_usd"],
            rationale=row["rationale"] or "",
        )
    try:
        record = place_limit_order(suggestion, dry_run=False)
    except LiveTradingDisabled as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1) from exc
    console.print(record)


if __name__ == "__main__":
    app()
