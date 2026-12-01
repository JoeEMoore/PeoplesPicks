"""Export Canva-ready PNG charts from 2025 strategy backtests."""

from __future__ import annotations

import json
from pathlib import Path

import matplotlib.pyplot as plt
import matplotlib.ticker as mtick
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "processed" / "strategies"
OUT = ROOT / "data" / "processed" / "charts" / "presentation_2025"
OUT.mkdir(parents=True, exist_ok=True)

# Prefer season-tagged 2025 reports; include filtered strategies not always in compare.json
STRATEGIES = [
    "reddit_consensus_no_big_fav",
    "reddit_consensus",
    "reddit_consensus_no_extremes",
    "reddit_spread_only",
    "reddit_ml_only",
    "reddit_spread_sentiment",
    "closing_dog",
    "home_ml",
    "closing_home_spread",
    "closing_favorite",
]

COLORS = {
    "reddit_consensus_no_big_fav": "#0d7377",
    "reddit_consensus": "#264653",
    "reddit_consensus_no_extremes": "#2a9d8f",
    "reddit_spread_only": "#148f77",
    "reddit_ml_only": "#9b2226",
    "reddit_spread_sentiment": "#1d3557",
    "closing_dog": "#457b9d",
    "home_ml": "#e9c46a",
    "closing_home_spread": "#f4a261",
    "closing_favorite": "#e76f51",
}

LABELS = {
    "reddit_consensus_no_big_fav": "Consensus (no big fav)",
    "reddit_consensus": "Reddit consensus",
    "reddit_consensus_no_extremes": "Consensus (no extremes)",
    "reddit_spread_only": "Spread only",
    "reddit_ml_only": "ML only",
    "reddit_spread_sentiment": "Spread + sentiment",
    "closing_dog": "Closing dog",
    "home_ml": "Home ML",
    "closing_home_spread": "Home spread",
    "closing_favorite": "Closing favorite",
}


def style() -> None:
    plt.rcParams.update(
        {
            "figure.facecolor": "#f7f7f5",
            "axes.facecolor": "#ffffff",
            "axes.edgecolor": "#c8c8c4",
            "axes.labelcolor": "#1a1a1a",
            "axes.titleweight": "bold",
            "axes.titlesize": 14,
            "axes.labelsize": 11,
            "xtick.color": "#333",
            "ytick.color": "#333",
            "grid.color": "#e6e6e2",
            "grid.linestyle": "-",
            "grid.linewidth": 0.8,
            "font.size": 11,
            "legend.frameon": False,
            "figure.dpi": 160,
            "savefig.dpi": 200,
            "savefig.bbox": "tight",
            "savefig.facecolor": "#f7f7f5",
        }
    )


def load_payload(name: str) -> dict | None:
    for path in (DATA / f"backtest_{name}_2025.json", DATA / f"backtest_{name}.json"):
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8"))
    return None


def money(ax) -> None:
    ax.yaxis.set_major_formatter(mtick.FormatStrFormatter("$%.0f"))


def save(fig: plt.Figure, stem: str) -> Path:
    path = OUT / f"{stem}.png"
    fig.savefig(path)
    plt.close(fig)
    print(f"wrote {path}")
    return path


def main() -> None:
    style()
    summaries = []
    frames: list[pd.DataFrame] = []

    for name in STRATEGIES:
        payload = load_payload(name)
        if not payload:
            print(f"skip missing {name}")
            continue
        rows = payload.get("trade_rows") or []
        df = pd.DataFrame(rows)
        if not df.empty:
            df["kickoff"] = pd.to_datetime(df["kickoff"], utc=True, errors="coerce")
            df["week"] = df["game_id"].astype(str).str.split("_").str[1]
            df["side"] = np.where(df["pick_team"] == df["home_team"], "home", "away")
            df["bucket"] = df["entry_price"].apply(
                lambda x: (
                    "favorite"
                    if pd.notna(x) and x < 0
                    else ("dog" if pd.notna(x) and x > 0 else "even")
                )
            )
            df["strategy"] = name
            frames.append(df)

        decided = int(payload.get("decided") or 0)
        pnl = float(payload.get("total_pnl_usd") or 0)
        stake = float(payload.get("stake_usd") or 10)
        summaries.append(
            {
                "strategy": name,
                "label": LABELS.get(name, name),
                "bets": decided,
                "wins": int(payload.get("wins") or 0),
                "losses": int(payload.get("losses") or 0),
                "hit_rate": float(payload.get("hit_rate") or 0),
                "pnl_usd": pnl,
                "roi": (pnl / (decided * stake)) if decided else 0.0,
                "color": COLORS.get(name, "#555555"),
            }
        )

    summary = pd.DataFrame(summaries).sort_values("pnl_usd", ascending=True)
    trades = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
    decided = trades[trades["pnl_usd"].notna()].copy() if not trades.empty else trades

    # 1) PnL bar chart
    fig, ax = plt.subplots(figsize=(10, 6.2))
    colors = [COLORS.get(s, "#555") for s in summary["strategy"]]
    bars = ax.barh(summary["label"], summary["pnl_usd"], color=colors, height=0.72)
    ax.axvline(0, color="#222", linewidth=1)
    ax.set_title("2025 Strategy PnL ($10 / bet, nflverse settlement)")
    ax.set_xlabel("Total PnL (USD)")
    ax.grid(axis="x", alpha=0.7)
    money(ax)
    for bar, pnl, bets, hit in zip(
        bars, summary["pnl_usd"], summary["bets"], summary["hit_rate"]
    ):
        x = bar.get_width()
        pad = 4 if x >= 0 else -4
        ha = "left" if x >= 0 else "right"
        ax.text(
            x + pad,
            bar.get_y() + bar.get_height() / 2,
            f"${pnl:+.0f}  ·  {bets} bets  ·  {hit:.0%}",
            va="center",
            ha=ha,
            fontsize=9,
            color="#222",
        )
    ax.set_xlim(summary["pnl_usd"].min() - 70, summary["pnl_usd"].max() + 90)
    save(fig, "01_pnl_by_strategy_2025")

    # 2) Hit rate vs PnL scatter
    fig, ax = plt.subplots(figsize=(9, 6))
    for _, row in summary.iterrows():
        ax.scatter(
            row["hit_rate"] * 100,
            row["pnl_usd"],
            s=max(80, row["bets"] * 0.9),
            color=row["color"],
            zorder=3,
            edgecolor="white",
            linewidth=0.8,
        )
        ax.annotate(
            row["label"],
            (row["hit_rate"] * 100, row["pnl_usd"]),
            textcoords="offset points",
            xytext=(8, 4),
            fontsize=9,
        )
    ax.axhline(0, color="#222", linewidth=1)
    ax.set_title("Hit Rate vs PnL — high win% can still lose money")
    ax.set_xlabel("Hit rate (%)")
    ax.set_ylabel("Total PnL (USD)")
    ax.grid(True, alpha=0.7)
    money(ax)
    save(fig, "02_hit_rate_vs_pnl_2025")

    # 3) Equity curves for top strategies
    focus = [
        "reddit_consensus_no_big_fav",
        "reddit_consensus",
        "reddit_consensus_no_extremes",
        "closing_favorite",
        "home_ml",
    ]
    fig, ax = plt.subplots(figsize=(10.5, 6))
    for name in focus:
        sub = decided[decided["strategy"] == name].sort_values("kickoff")
        if sub.empty:
            continue
        eq = sub["pnl_usd"].cumsum()
        ax.plot(
            sub["kickoff"],
            eq,
            label=LABELS.get(name, name),
            color=COLORS.get(name, "#555"),
            linewidth=2.2 if "reddit" in name else 1.6,
            alpha=0.95 if "reddit" in name else 0.75,
        )
    ax.axhline(0, color="#222", linewidth=1)
    ax.set_title("2025 Equity Curves (selected strategies)")
    ax.set_xlabel("Kickoff date")
    ax.set_ylabel("Cumulative PnL (USD)")
    ax.legend(loc="best")
    ax.grid(True, alpha=0.7)
    money(ax)
    fig.autofmt_xdate()
    save(fig, "03_equity_curves_2025")

    # 4) Weekly PnL for best strategy
    best = "reddit_consensus_no_big_fav"
    best_df = decided[decided["strategy"] == best].copy()
    if not best_df.empty:
        weekly = (
            best_df.groupby("week", dropna=False)["pnl_usd"]
            .sum()
            .reset_index()
            .sort_values("week", key=lambda s: pd.to_numeric(s, errors="coerce"))
        )
        fig, ax = plt.subplots(figsize=(10.5, 5.2))
        bar_colors = ["#0d7377" if v >= 0 else "#e76f51" for v in weekly["pnl_usd"]]
        ax.bar(weekly["week"].astype(str), weekly["pnl_usd"], color=bar_colors)
        ax.axhline(0, color="#222", linewidth=1)
        ax.set_title("Weekly PnL — Consensus (no big fav), 2025")
        ax.set_xlabel("NFL week")
        ax.set_ylabel("Weekly PnL (USD)")
        ax.grid(axis="y", alpha=0.7)
        money(ax)
        save(fig, "04_weekly_pnl_no_big_fav_2025")

        # 5) Favorite vs dog breakdown for best strategy
        bucket = (
            best_df.groupby("bucket")
            .agg(
                bets=("pnl_usd", "count"),
                wins=("won", lambda s: int((s == True).sum())),  # noqa: E712
                pnl=("pnl_usd", "sum"),
            )
            .reindex(["favorite", "even", "dog"])
            .dropna(how="all")
            .reset_index()
        )
        bucket["hit"] = bucket.apply(
            lambda r: (r["wins"] / r["bets"]) if r["bets"] else 0, axis=1
        )
        fig, axes = plt.subplots(1, 2, figsize=(10.5, 4.8))
        axes[0].bar(
            bucket["bucket"],
            bucket["pnl"],
            color=["#e76f51", "#aaaaaa", "#0d7377"][: len(bucket)],
        )
        axes[0].axhline(0, color="#222", linewidth=1)
        axes[0].set_title("PnL by odds bucket")
        axes[0].set_ylabel("PnL (USD)")
        money(axes[0])
        axes[0].grid(axis="y", alpha=0.7)

        axes[1].bar(
            bucket["bucket"],
            bucket["hit"] * 100,
            color=["#e76f51", "#aaaaaa", "#0d7377"][: len(bucket)],
        )
        axes[1].set_title("Hit rate by odds bucket")
        axes[1].set_ylabel("Hit rate (%)")
        axes[1].grid(axis="y", alpha=0.7)
        for i, row in bucket.iterrows():
            axes[0].text(
                i,
                row["pnl"] + (3 if row["pnl"] >= 0 else -8),
                f"${row['pnl']:+.0f}\n(n={int(row['bets'])})",
                ha="center",
                fontsize=9,
            )
            axes[1].text(
                i,
                row["hit"] * 100 + 1.2,
                f"{row['hit']:.0%}",
                ha="center",
                fontsize=9,
            )
        fig.suptitle("Consensus (no big fav) — favorite vs dog, 2025", fontweight="bold")
        fig.tight_layout()
        save(fig, "05_fav_vs_dog_no_big_fav_2025")

        # 6) Pick-kind breakdown
        if "pick_kind" in best_df.columns:
            kind = (
                best_df.groupby("pick_kind")
                .agg(bets=("pnl_usd", "count"), pnl=("pnl_usd", "sum"), wins=("won", "sum"))
                .sort_values("pnl", ascending=True)
                .reset_index()
            )
            fig, ax = plt.subplots(figsize=(8.5, 4.8))
            ax.barh(
                kind["pick_kind"].astype(str),
                kind["pnl"],
                color=["#0d7377" if v >= 0 else "#e76f51" for v in kind["pnl"]],
            )
            ax.axvline(0, color="#222", linewidth=1)
            ax.set_title("PnL by pick type — Consensus (no big fav), 2025")
            ax.set_xlabel("PnL (USD)")
            money(ax)
            ax.grid(axis="x", alpha=0.7)
            for y, row in kind.iterrows():
                ax.text(
                    row["pnl"] + (3 if row["pnl"] >= 0 else -3),
                    y,
                    f"${row['pnl']:+.0f} (n={int(row['bets'])})",
                    va="center",
                    ha="left" if row["pnl"] >= 0 else "right",
                    fontsize=9,
                )
            save(fig, "06_pnl_by_pick_kind_no_big_fav_2025")

    # 7) Summary KPI card-style figure for Canva
    top = summary.sort_values("pnl_usd", ascending=False).iloc[0]
    fig, ax = plt.subplots(figsize=(10, 3.2))
    ax.axis("off")
    lines = [
        "People-Picks · 2025 REG backtest snapshot",
        f"Best strategy: {top['label']}",
        f"PnL ${top['pnl_usd']:+.2f}   |   Hit {top['hit_rate']:.1%}   |   Bets {int(top['bets'])}   |   ROI {top['roi']:.1%}",
        "Settlement: nflverse closing odds · Stake $10 · Reddit: r/nflbets + NFL-filtered r/sportsbook",
    ]
    ax.text(0.02, 0.72, lines[0], fontsize=13, fontweight="bold", transform=ax.transAxes)
    ax.text(0.02, 0.48, lines[1], fontsize=16, fontweight="bold", color="#0d7377", transform=ax.transAxes)
    ax.text(0.02, 0.28, lines[2], fontsize=12, transform=ax.transAxes)
    ax.text(0.02, 0.08, lines[3], fontsize=9.5, color="#555", transform=ax.transAxes)
    save(fig, "00_kpi_banner_2025")

    # Also dump a tiny CSV for slide tables
    csv_path = OUT / "summary_table_2025.csv"
    summary.sort_values("pnl_usd", ascending=False).to_csv(csv_path, index=False)
    print(f"wrote {csv_path}")
    print(f"\nAll charts in: {OUT}")


if __name__ == "__main__":
    main()
