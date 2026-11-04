"""Compare 2026 W1-4 holdout vs 2025 W1-4 on same strategy — volume & signal quality."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]


def load_decided(path: Path) -> pd.DataFrame:
    d = json.loads(path.read_text(encoding="utf-8"))
    df = pd.DataFrame(d["trade_rows"])
    return df[df["pnl_usd"].notna()].copy()


def summary(dec: pd.DataFrame, label: str) -> None:
    w = int((dec["won"] == True).sum())  # noqa: E712
    l = int((dec["won"] == False).sum())  # noqa: E712
    pnl = float(dec["pnl_usd"].sum())
    print(f"=== {label} ===")
    print(f"bets={len(dec)} W-L={w}-{l} hit={w / (w + l):.1%} pnl=${pnl:+.2f}")
    print("by kind:")
    for k, g in dec.groupby("pick_kind"):
        ww = int((g["won"] == True).sum())  # noqa: E712
        ll = int((g["won"] == False).sum())  # noqa: E712
        print(
            f"  {k}: n={len(g)} {ww}-{ll} hit={ww / (ww + ll):.1%} "
            f"pnl=${float(g['pnl_usd'].sum()):+.2f}"
        )
    dec = dec.copy()
    dec["week"] = dec["game_id"].astype(str).str.split("_").str[1]
    print("by week:")
    for week, g in dec.groupby("week"):
        ww = int((g["won"] == True).sum())  # noqa: E712
        ll = int((g["won"] == False).sum())  # noqa: E712
        print(
            f"  W{week}: n={len(g)} {ww}-{ll} hit={ww / (ww + ll):.1%} "
            f"pnl=${float(g['pnl_usd'].sum()):+.2f}"
        )
    print()


def strength(dec: pd.DataFrame, label: str) -> None:
    mentions, scores, posts_used = [], [], []
    for m in dec.get("meta", []):
        if not isinstance(m, dict):
            continue
        if m.get("mentions") is not None:
            mentions.append(float(m["mentions"]))
        if m.get("weighted_score") is not None:
            scores.append(float(m["weighted_score"]))
        if m.get("posts_used") is not None:
            posts_used.append(float(m["posts_used"]))
    print(f"=== SIGNAL STRENGTH {label} ===")
    if mentions:
        print(f"  consensus mentions: mean={np.mean(mentions):.2f} median={np.median(mentions):.1f}")
    if scores:
        print(f"  weighted_score: mean={np.mean(scores):.2f} median={np.median(scores):.1f}")
    if posts_used:
        print(f"  posts_used/game: mean={np.mean(posts_used):.2f} median={np.median(posts_used):.1f}")
    if not mentions and not scores and not posts_used:
        print("  (no meta fields)")
    print()


def big_dogs(dec: pd.DataFrame, label: str) -> None:
    d = dec[dec["entry_price"].notna() & (dec["entry_price"] > 150)]
    if d.empty:
        print(f"{label} big_dog: none")
        return
    w = int((d["won"] == True).sum())  # noqa: E712
    l = int((d["won"] == False).sum())  # noqa: E712
    print(
        f"{label} big_dog: n={len(d)} {w}-{l} "
        f"pnl=${float(d['pnl_usd'].sum()):+.2f}"
    )


def posts_in_window(posts: list, start: str, end: str) -> int:
    n = 0
    for p in posts:
        ts = p.get("created_utc") or 0
        d = datetime.fromtimestamp(ts, tz=timezone.utc).date().isoformat()
        if start <= d <= end:
            n += 1
    return n


def main() -> None:
    holdout = json.loads(
        (ROOT / "data/processed/strategies/backtest_reddit_consensus_no_big_fav_2026_w1_w4.json").read_text(
            encoding="utf-8"
        )
    )
    posts26 = json.loads(
        (ROOT / "reddit_consensus/data/raw/posts_holdout_2026_w1_w4.json").read_text(encoding="utf-8")
    )
    posts25 = json.loads(
        (ROOT / "reddit_consensus/data/raw/posts_season_2025_nflbets_sportsbook.json").read_text(
            encoding="utf-8"
        )
    )

    dec26 = load_decided(
        ROOT / "data/processed/strategies/backtest_reddit_consensus_no_big_fav_2026_w1_w4.json"
    )
    all25 = load_decided(ROOT / "data/processed/strategies/backtest_reddit_consensus_no_big_fav.json")
    all25["week"] = all25["game_id"].astype(str).str.split("_").str[1].astype(int)
    dec25 = all25[all25["week"].isin([1, 2, 3, 4])].copy()

    summary(dec25, "2025 W1-4 (same strategy; part of season we tuned on)")
    print(f"2025 W1-4 decided games: {dec25['game_id'].nunique()} / 64")
    print(f"2026 W1-4 skipped: {holdout.get('skipped_games')}  decided games: {dec26['game_id'].nunique()} / 64")
    summary(dec26, "2026 W1-4 HOLDOUT")

    print("=== POST POOL (Sep 2 – Oct 6 window) ===")
    print("2026 fresh:", posts26["meta"].get("counts_by_sub"), "total", posts26["meta"].get("post_count"))
    n25 = posts_in_window(posts25["posts"], "2025-09-02", "2025-10-06")
    print(f"2025 merged in same calendar window: {n25}")
    print()

    strength(dec25, "2025 W1-4")
    strength(dec26, "2026 W1-4")
    big_dogs(dec25, "2025 W1-4")
    big_dogs(dec26, "2026 W1-4")


if __name__ == "__main__":
    main()
