import json
from collections import defaultdict
from pathlib import Path

d = json.loads(
    Path("reddit_consensus/data/processed/backtest_reddit_poly_season_2025.json").read_text(
        encoding="utf-8"
    )
)
rows = d["trade_rows"]

by_day: dict[str, float] = defaultdict(float)
for r in rows:
    day = (r.get("kickoff") or "")[:10]
    if r.get("pnl_usd") is not None and day:
        by_day[day] += float(r["pnl_usd"])

equity = []
eq = 0.0
for day in sorted(by_day):
    eq += by_day[day]
    equity.append({"date": day, "daily": round(by_day[day], 2), "equity": round(eq, 2)})

by_kind: dict = defaultdict(lambda: {"n": 0, "w": 0, "l": 0, "pnl": 0.0})
for r in rows:
    k = r["pick_kind"]
    by_kind[k]["n"] += 1
    if r["won"] is True:
        by_kind[k]["w"] += 1
    elif r["won"] is False:
        by_kind[k]["l"] += 1
    if r.get("pnl_usd") is not None:
        by_kind[k]["pnl"] += float(r["pnl_usd"])

by_team: dict = defaultdict(lambda: {"n": 0, "w": 0, "l": 0, "pnl": 0.0})
for r in rows:
    t = r["pick_team"]
    by_team[t]["n"] += 1
    if r["won"] is True:
        by_team[t]["w"] += 1
    elif r["won"] is False:
        by_team[t]["l"] += 1
    if r.get("pnl_usd") is not None:
        by_team[t]["pnl"] += float(r["pnl_usd"])

teams_sorted = sorted(by_team.items(), key=lambda x: x[1]["pnl"], reverse=True)

by_week: dict = defaultdict(lambda: {"n": 0, "w": 0, "l": 0, "pnl": 0.0})
for r in rows:
    parts = (r.get("game_id") or "").split("_")
    week = parts[1] if len(parts) > 1 else "?"
    by_week[week]["n"] += 1
    if r["won"] is True:
        by_week[week]["w"] += 1
    elif r["won"] is False:
        by_week[week]["l"] += 1
    if r.get("pnl_usd") is not None:
        by_week[week]["pnl"] += float(r["pnl_usd"])

scored = [r for r in rows if r.get("pnl_usd") is not None]
top = sorted(scored, key=lambda x: x["pnl_usd"], reverse=True)[:12]
bot = sorted(scored, key=lambda x: x["pnl_usd"])[:12]

ha: dict = defaultdict(lambda: {"n": 0, "w": 0, "l": 0, "pnl": 0.0})
for r in rows:
    side = "home" if r["pick_team"] == r["home_team"] else "away"
    ha[side]["n"] += 1
    if r["won"] is True:
        ha[side]["w"] += 1
    elif r["won"] is False:
        ha[side]["l"] += 1
    if r.get("pnl_usd") is not None:
        ha[side]["pnl"] += float(r["pnl_usd"])

fd: dict = defaultdict(lambda: {"n": 0, "w": 0, "l": 0, "pnl": 0.0})
for r in rows:
    odds = r.get("entry_price")
    if odds is None:
        continue
    bucket = "favorite" if odds < 0 else ("dog" if odds > 0 else "even")
    fd[bucket]["n"] += 1
    if r["won"] is True:
        fd[bucket]["w"] += 1
    elif r["won"] is False:
        fd[bucket]["l"] += 1
    if r.get("pnl_usd") is not None:
        fd[bucket]["pnl"] += float(r["pnl_usd"])


def hit(v: dict) -> float:
    den = v["w"] + v["l"]
    return round(v["w"] / den, 3) if den else 0.0


def fmt_pick(r: dict) -> dict:
    return {
        "game": f"{r['away_team']}@{r['home_team']}",
        "pick": r["pick_label"],
        "kind": r["pick_kind"],
        "odds": r["entry_price"],
        "pnl": round(float(r["pnl_usd"]), 2),
        "kickoff": (r.get("kickoff") or "")[:10],
        "won": r["won"],
    }


out = {
    "summary": {k: d[k] for k in d if k != "trade_rows"},
    "equity": equity,
    "by_kind": {
        k: {**v, "pnl": round(v["pnl"], 2), "hit": hit(v)} for k, v in by_kind.items()
    },
    "teams": [
        {
            "team": t,
            "n": v["n"],
            "w": v["w"],
            "l": v["l"],
            "pnl": round(v["pnl"], 2),
            "hit": hit(v),
        }
        for t, v in teams_sorted
    ],
    "weeks": [
        {
            "week": w,
            "pnl": round(v["pnl"], 2),
            "n": v["n"],
            "w": v["w"],
            "l": v["l"],
            "hit": hit(v),
        }
        for w, v in sorted(by_week.items())
    ],
    "top": [fmt_pick(r) for r in top],
    "bot": [fmt_pick(r) for r in bot],
    "ha": {k: {**v, "pnl": round(v["pnl"], 2), "hit": hit(v)} for k, v in ha.items()},
    "fd": {k: {**v, "pnl": round(v["pnl"], 2), "hit": hit(v)} for k, v in fd.items()},
}

Path("data/processed").mkdir(parents=True, exist_ok=True)
Path("data/processed/backtest_viz_payload.json").write_text(
    json.dumps(out, indent=2), encoding="utf-8"
)
print("equity", len(equity), "final", equity[-1] if equity else None)
print("kinds", out["by_kind"])
print("top5 teams", out["teams"][:5])
print("worst5", out["teams"][-5:])
print("ha", out["ha"])
print("fd", out["fd"])
