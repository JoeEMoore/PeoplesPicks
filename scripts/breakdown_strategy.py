"""Print category breakdown tables for a strategy backtest JSON."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import pandas as pd


def summarize(g: pd.DataFrame) -> pd.Series:
    w = (g["won"] == True).sum()  # noqa: E712
    l = (g["won"] == False).sum()  # noqa: E712
    graded = w + l
    pnl = float(g["pnl_usd"].sum())
    staked = float(g["stake_usd"].sum())
    return pd.Series(
        {
            "bets": len(g),
            "wins": int(w),
            "losses": int(l),
            "hit_rate": (w / graded) if graded else None,
            "pnl": pnl,
            "roi": (pnl / staked) if staked else None,
        }
    )


def price_bucket(x) -> str:
    if pd.isna(x):
        return "unknown"
    if x < -150:
        return "big_fav (<-150)"
    if x < 0:
        return "fav (-150..-100)"
    if x <= 150:
        return "dog (+100..+150)"
    return "big_dog (>+150)"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("path", type=Path)
    args = ap.parse_args()
    d = json.loads(args.path.read_text(encoding="utf-8"))
    df = pd.DataFrame(d["trade_rows"])
    dec = df[df["pnl_usd"].notna()].copy()
    wins = int((dec["won"] == True).sum())  # noqa: E712
    losses = int((dec["won"] == False).sum())  # noqa: E712
    graded = wins + losses
    hit = wins / graded if graded else 0.0
    pnl = float(dec["pnl_usd"].sum())
    print(
        f"TOTAL bets={len(dec)} W-L={wins}-{losses} hit={hit:.1%} pnl=${pnl:+.2f}"
    )
    print("kinds", dec["pick_kind"].value_counts().to_dict())

    dec["side"] = (dec["pick_team"] == dec["home_team"]).map({True: "home", False: "away"})
    dec["odds_bucket"] = dec["entry_price"].map(price_bucket)
    dec["week"] = dec["game_id"].astype(str).str.split("_").str[1]

    pd.set_option("display.width", 160)
    pd.set_option("display.float_format", lambda v: f"{v:.4f}")

    print("\n=== BY KIND ===")
    print(
        dec.groupby("pick_kind")
        .apply(summarize, include_groups=False)
        .sort_values("pnl", ascending=False)
        .to_string()
    )
    print("\n=== BY SIDE ===")
    print(
        dec.groupby("side")
        .apply(summarize, include_groups=False)
        .sort_values("pnl", ascending=False)
        .to_string()
    )
    print("\n=== BY ODDS BUCKET ===")
    print(
        dec.groupby("odds_bucket")
        .apply(summarize, include_groups=False)
        .sort_values("pnl", ascending=False)
        .to_string()
    )
    print("\n=== KIND x SIDE ===")
    print(
        dec.groupby(["pick_kind", "side"])
        .apply(summarize, include_groups=False)
        .sort_values("pnl", ascending=False)
        .to_string()
    )
    print("\n=== BY WEEK ===")
    print(dec.groupby("week").apply(summarize, include_groups=False).to_string())


if __name__ == "__main__":
    main()
