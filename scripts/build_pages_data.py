"""
Build static GitHub Pages data + HTML under docs/.

Reads laptop backtest / search artifacts from data/processed/ and emits:
  docs/data/*.json
  docs/assets/charts/2025/*.png
  docs/*.html (and nested pages)

Does not touch Reddit caches. Re-run after new backtests.
"""

from __future__ import annotations

import json
import re
import shutil
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
STRAT_DIR = ROOT / "data" / "processed" / "strategies"
SEARCH_DIR = ROOT / "data" / "processed" / "search"
CHARTS_SRC = ROOT / "data" / "processed" / "charts" / "presentation_2025"
DOCS = ROOT / "docs"
DATA_OUT = DOCS / "data"
CHARTS_OUT = DOCS / "assets" / "charts" / "2025"

PAST_SEASONS = [2021, 2022, 2023, 2024, 2025]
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

# Hero set for interactive equity / kind / fav-dog charts (matches presentation script).
HERO_STRATEGIES = [
    "reddit_consensus_no_big_fav",
    "reddit_consensus",
    "reddit_consensus_no_extremes",
    "reddit_spread_only",
    "reddit_ml_only",
]


def load_json(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def summary_from_payload(payload: dict[str, Any], *, source: str) -> dict[str, Any]:
    return {
        "strategy": payload.get("strategy"),
        "season": payload.get("season"),
        "decided": payload.get("decided"),
        "wins": payload.get("wins"),
        "losses": payload.get("losses"),
        "hit_rate": payload.get("hit_rate"),
        "total_pnl_usd": payload.get("total_pnl_usd"),
        "stake_usd": payload.get("stake_usd", 10.0),
        "skipped_games": payload.get("skipped_games"),
        "games": payload.get("games"),
        "game_types": payload.get("game_types"),
        "notes": payload.get("notes"),
        "source_file": source,
    }


def season_path(name: str, season: int) -> Path:
    return STRAT_DIR / f"backtest_{name}_{season}.json"


def special_path(name: str, suffix: str) -> Path:
    return STRAT_DIR / f"backtest_{name}_{suffix}.json"


def hit(v: dict[str, Any]) -> float:
    den = int(v.get("w", 0)) + int(v.get("l", 0))
    return round(v["w"] / den, 3) if den else 0.0


def viz_from_rows(rows: list[dict[str, Any]]) -> dict[str, Any]:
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
    by_week: dict = defaultdict(lambda: {"n": 0, "w": 0, "l": 0, "pnl": 0.0})
    fd: dict = defaultdict(lambda: {"n": 0, "w": 0, "l": 0, "pnl": 0.0})
    for r in rows:
        k = r.get("pick_kind") or "?"
        by_kind[k]["n"] += 1
        if r.get("won") is True:
            by_kind[k]["w"] += 1
        elif r.get("won") is False:
            by_kind[k]["l"] += 1
        if r.get("pnl_usd") is not None:
            by_kind[k]["pnl"] += float(r["pnl_usd"])

        parts = str(r.get("game_id") or "").split("_")
        week = parts[1] if len(parts) > 1 else "?"
        by_week[week]["n"] += 1
        if r.get("won") is True:
            by_week[week]["w"] += 1
        elif r.get("won") is False:
            by_week[week]["l"] += 1
        if r.get("pnl_usd") is not None:
            by_week[week]["pnl"] += float(r["pnl_usd"])

        odds = r.get("entry_price")
        if odds is None:
            continue
        bucket = "favorite" if odds < 0 else ("dog" if odds > 0 else "even")
        fd[bucket]["n"] += 1
        if r.get("won") is True:
            fd[bucket]["w"] += 1
        elif r.get("won") is False:
            fd[bucket]["l"] += 1
        if r.get("pnl_usd") is not None:
            fd[bucket]["pnl"] += float(r["pnl_usd"])

    return {
        "equity": equity,
        "by_kind": {
            k: {**v, "pnl": round(v["pnl"], 2), "hit": hit(v)} for k, v in by_kind.items()
        },
        "weeks": [
            {
                "week": w,
                "pnl": round(v["pnl"], 2),
                "n": v["n"],
                "w": v["w"],
                "l": v["l"],
                "hit": hit(v),
            }
            for w, v in sorted(by_week.items(), key=lambda x: (len(x[0]), x[0]))
        ],
        "fd": {k: {**v, "pnl": round(v["pnl"], 2), "hit": hit(v)} for k, v in fd.items()},
    }


def inventory_expected() -> list[tuple[str, Path]]:
    expected: list[tuple[str, Path]] = []
    for name in STRATEGIES:
        for season in PAST_SEASONS:
            expected.append((f"{name}/{season}", season_path(name, season)))
    expected.append(
        ("no_big_fav/2026_to_date", special_path("reddit_consensus_no_big_fav", "2026_to_date"))
    )
    expected.append(
        ("no_big_fav/2026_w1_w4", special_path("reddit_consensus_no_big_fav", "2026_w1_w4"))
    )
    expected.append(
        (
            "no_extremes/2026_to_date",
            special_path("reddit_consensus_no_extremes", "2026_to_date"),
        )
    )
    expected.append(("search/astar_best", SEARCH_DIR / "astar_best.json"))
    expected.append(("search/astar_log", SEARCH_DIR / "astar_log.json"))
    return expected


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def build_data() -> dict[str, Any]:
    missing = [(label, p) for label, p in inventory_expected() if not p.exists()]
    if missing:
        lines = "\n".join(f"  - {label}: {path}" for label, path in missing)
        raise SystemExit(f"Missing required pages artifacts:\n{lines}")

    catalog_rows: list[dict[str, Any]] = []
    seasons_payload: dict[str, Any] = {}
    strategies_payload: dict[str, Any] = {}
    viz_2025: dict[str, Any] = {}

    for season in PAST_SEASONS:
        season_rows = []
        for name in STRATEGIES:
            path = season_path(name, season)
            payload = load_json(path)
            assert payload is not None
            row = summary_from_payload(payload, source=path.name)
            season_rows.append(row)
            catalog_rows.append(row)

            if name in HERO_STRATEGIES and season == 2025:
                viz_2025[name] = viz_from_rows(payload.get("trade_rows") or [])

        seasons_payload[str(season)] = {
            "season": season,
            "strategies": season_rows,
            "label": f"NFL {season} (REG)",
        }

    for name in STRATEGIES:
        by_season = []
        equity_multi = []
        for season in PAST_SEASONS:
            path = season_path(name, season)
            payload = load_json(path)
            assert payload is not None
            by_season.append(summary_from_payload(payload, source=path.name))
            if name in HERO_STRATEGIES:
                viz = viz_from_rows(payload.get("trade_rows") or [])
                # Offset equity series by season tag for multi-year charts
                for pt in viz["equity"]:
                    equity_multi.append(
                        {
                            "date": pt["date"],
                            "equity": pt["equity"],
                            "daily": pt["daily"],
                            "season": season,
                        }
                    )
        strategies_payload[name] = {
            "id": name,
            "label": LABELS[name],
            "color": COLORS[name],
            "seasons": by_season,
            "equity": equity_multi if name in HERO_STRATEGIES else [],
            "viz_2025": viz_2025.get(name),
        }

    # Current 2026 to-date
    current_rows = []
    for name, suffix in (
        ("reddit_consensus_no_big_fav", "2026_to_date"),
        ("reddit_consensus_no_extremes", "2026_to_date"),
    ):
        path = special_path(name, suffix)
        payload = load_json(path)
        assert payload is not None
        row = summary_from_payload(payload, source=path.name)
        row["window"] = "2026_to_date"
        row["status"] = "in_progress"
        current_rows.append(row)
        catalog_rows.append(row)

    current = {
        "label": "2026 season to date (in progress)",
        "note": "Partial season — not a completed-year result.",
        "strategies": current_rows,
    }

    # Holdout W1–W4 + A* blind from search log
    holdout_rows = []
    path_hold = special_path("reddit_consensus_no_big_fav", "2026_w1_w4")
    payload_hold = load_json(path_hold)
    assert payload_hold is not None
    holdout_rows.append(
        {
            **summary_from_payload(payload_hold, source=path_hold.name),
            "window": "2026_w1_w4",
            "role": "blind_baseline",
        }
    )

    astar_best = load_json(SEARCH_DIR / "astar_best.json")
    astar_log = load_json(SEARCH_DIR / "astar_log.json")
    assert astar_best and astar_log
    blind = astar_log.get("blind_holdout") or {}
    baselines = (blind.get("baselines") or {}) if blind else (astar_log.get("baselines") or {})
    # Prefer blind block baselines; also include astar_best blind metrics
    holdout_compare = {
        "window": "2026_w1_w4",
        "note": (
            "Blind marketing holdout. Never used inside A* neighbor acceptance or search h. "
            "A* config is reported only — not registered as reddit_consensus_astar."
        ),
        "astar_best": blind.get("astar_best"),
        "baselines": baselines,
        "file_baseline_no_big_fav": summary_from_payload(
            payload_hold, source=path_hold.name
        ),
    }

    search_bundle = {
        "run_at": astar_best.get("run_at"),
        "train_seasons": astar_best.get("train_seasons"),
        "search_holdout_season": astar_best.get("search_holdout_season"),
        "best": astar_best.get("best"),
        "registry_note": astar_best.get("registry_note"),
        "baselines_search_holdout": astar_log.get("baselines"),
        "blind_holdout": blind,
        "hyperparameters": astar_log.get("hyperparameters"),
        "expansions": astar_log.get("expansions"),
        "evaluations": astar_log.get("evaluations"),
    }

    # Charts
    CHARTS_OUT.mkdir(parents=True, exist_ok=True)
    chart_files = []
    for png in sorted(CHARTS_SRC.glob("*.png")):
        dest = CHARTS_OUT / png.name
        shutil.copy2(png, dest)
        chart_files.append(f"assets/charts/2025/{png.name}")
    csv_src = CHARTS_SRC / "summary_table_2025.csv"
    if csv_src.exists():
        shutil.copy2(csv_src, CHARTS_OUT / csv_src.name)

    meta = {
        "built_at": datetime.now(timezone.utc).isoformat(),
        "stake_usd": 10.0,
        "reg_only_default": True,
        "strategies": [
            {"id": s, "label": LABELS[s], "color": COLORS[s]} for s in STRATEGIES
        ],
        "past_seasons": PAST_SEASONS,
        "charts_2025": chart_files,
        "missing_count": 0,
        "inventory_count": len(catalog_rows),
    }

    write_json(DATA_OUT / "meta.json", meta)
    write_json(DATA_OUT / "catalog.json", {"rows": catalog_rows, "meta": meta})
    write_json(DATA_OUT / "seasons.json", seasons_payload)
    write_json(DATA_OUT / "strategies.json", strategies_payload)
    write_json(DATA_OUT / "viz_2025.json", viz_2025)
    write_json(DATA_OUT / "current.json", current)
    write_json(DATA_OUT / "holdout.json", holdout_compare)
    write_json(DATA_OUT / "search.json", search_bundle)
    # Curated copies for Inspectors who open data/search directly
    write_json(DATA_OUT / "search" / "astar_best.json", astar_best)
    write_json(
        DATA_OUT / "search" / "astar_blind.json",
        {
            "blind_holdout": blind,
            "baselines_search_holdout": astar_log.get("baselines"),
        },
    )
    summary_md = SEARCH_DIR / "astar_summary.md"
    if summary_md.exists():
        (DATA_OUT / "search").mkdir(parents=True, exist_ok=True)
        shutil.copy2(summary_md, DATA_OUT / "search" / "astar_summary.md")

    return meta


PAGE_SHELL = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>{title} · Peoples Picks</title>
  <link rel="preconnect" href="https://fonts.googleapis.com" />
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
  <link href="https://fonts.googleapis.com/css2?family=Fraunces:opsz,wght@9..144,500;9..144,700&family=Source+Sans+3:wght@400;600;700&display=swap" rel="stylesheet" />
  <link rel="stylesheet" href="{root}assets/css/site.css" />
  <script src="https://cdn.jsdelivr.net/npm/chart.js@4.4.7/dist/chart.umd.min.js" defer></script>
  <script src="{root}assets/js/site.js" defer></script>
</head>
<body data-root="{root}" data-page="{page}">
  <div class="bg-atmosphere" aria-hidden="true"></div>
  <header class="site-header">
    <a class="brand" href="{root}index.html">Peoples <span>Picks</span></a>
    <button class="nav-toggle" type="button" aria-expanded="false" aria-controls="site-nav">Menu</button>
    <nav id="site-nav" class="site-nav">
      <a href="{root}index.html" data-nav="home">Home</a>
      <a href="{root}current/index.html" data-nav="current">Current</a>
      <a href="{root}seasons/index.html" data-nav="seasons">Seasons</a>
      <a href="{root}strategies/index.html" data-nav="strategies">Strategies</a>
      <a href="{root}search/index.html" data-nav="search">A* Search</a>
      <a href="{root}holdout/index.html" data-nav="holdout">Holdout</a>
      <a href="{root}about.html" data-nav="about">About</a>
    </nav>
  </header>
  <main class="site-main">
{body}
  </main>
  <footer class="site-footer">
    <p>Peoples Picks · static backtest dashboard · stake $10 · REG-only defaults</p>
  </footer>
</body>
</html>
"""


def page(title: str, page_id: str, root: str, body: str) -> str:
    return PAGE_SHELL.format(title=title, page=page_id, root=root, body=body)


def write_html(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def build_html() -> None:
    # Home
    write_html(
        DOCS / "index.html",
        page(
            "Home",
            "home",
            "",
            """
    <section class="hero">
      <p class="eyebrow">NFL consensus research</p>
      <h1 class="brand-hero">Peoples Picks</h1>
      <p class="lede">Backtested Reddit-consensus and market baselines across seasons — with a held-out 2026 window and an A* filter search report.</p>
      <div class="cta-row">
        <a class="btn primary" href="current/index.html">Current season</a>
        <a class="btn" href="seasons/index.html">Past seasons</a>
        <a class="btn" href="search/index.html">A* results</a>
      </div>
    </section>
    <section class="section" data-mount="home-strip">
      <h2>Season strip</h2>
      <p class="section-lede">Completed years 2021–2025 plus 2026 to-date.</p>
      <div id="season-strip" class="pill-row"></div>
    </section>
    <section class="section">
      <h2>2025 snapshot charts</h2>
      <p class="section-lede">Presentation exports for the hero season.</p>
      <div id="home-charts" class="chart-grid"></div>
    </section>
    <section class="section">
      <h2>Explore</h2>
      <div class="card-grid link-cards">
        <a href="strategies/index.html"><strong>Strategies</strong><span>All algorithms with multi-season PnL.</span></a>
        <a href="holdout/index.html"><strong>Blind holdout</strong><span>2026 weeks 1–4 vs baselines and A*.</span></a>
        <a href="about.html"><strong>Methods</strong><span>Stake, REG-only, anti-leak notes.</span></a>
      </div>
    </section>
""",
        ),
    )

    # Seasons index + per-season
    season_links = "\n".join(
        f'        <a href="{y}.html"><strong>{y}</strong><span>Strategy comparison</span></a>'
        for y in PAST_SEASONS
    )
    write_html(
        DOCS / "seasons" / "index.html",
        page(
            "Seasons",
            "seasons",
            "../",
            f"""
    <section class="page-intro">
      <h1>Past seasons</h1>
      <p class="lede">Completed NFL seasons 2021–2025. Figures come from REG-only backtests at $10 stake.</p>
    </section>
    <section class="section">
      <div class="card-grid link-cards">
{season_links}
      </div>
    </section>
""",
        ),
    )
    for y in PAST_SEASONS:
        write_html(
            DOCS / "seasons" / f"{y}.html",
            page(
                f"Season {y}",
                "seasons",
                "../",
                f"""
    <section class="page-intro">
      <h1>Season {y}</h1>
      <p class="lede">Multi-strategy comparison for REG games.</p>
    </section>
    <section class="section">
      <div class="table-wrap"><table id="season-table" data-season="{y}"></table></div>
    </section>
    <section class="section">
      <h2>PnL by strategy</h2>
      <canvas id="season-pnl-chart" height="120"></canvas>
    </section>
    {"<section class='section'><h2>Presentation charts</h2><div id='season-charts' class='chart-grid'></div></section>" if y == 2025 else ""}
""",
            ),
        )

    write_html(
        DOCS / "current" / "index.html",
        page(
            "Current season",
            "current",
            "../",
            """
    <section class="page-intro">
      <h1>2026 to date</h1>
      <p class="lede"><span class="badge">In progress</span> Partial current season — not a final year result.</p>
    </section>
    <section class="section">
      <div class="table-wrap"><table id="current-table"></table></div>
    </section>
""",
        ),
    )

    write_html(
        DOCS / "holdout" / "index.html",
        page(
            "Holdout",
            "holdout",
            "../",
            """
    <section class="page-intro">
      <h1>2026 W1–W4 blind holdout</h1>
      <p class="lede">Marketing / claim window. Never fed into A* search <code>h</code> or neighbor acceptance.</p>
    </section>
    <section class="section">
      <div class="table-wrap"><table id="holdout-table"></table></div>
      <canvas id="holdout-chart" height="120"></canvas>
    </section>
""",
        ),
    )

    write_html(
        DOCS / "strategies" / "index.html",
        page(
            "Strategies",
            "strategies",
            "../",
            """
    <section class="page-intro">
      <h1>Strategies</h1>
      <p class="lede">Every Peoples Picks algorithm with season JSON on disk.</p>
    </section>
    <section class="section">
      <div id="strategy-catalog" class="card-grid link-cards"></div>
    </section>
""",
        ),
    )
    for name in STRATEGIES:
        write_html(
            DOCS / "strategies" / f"{name}.html",
            page(
                LABELS[name],
                "strategies",
                "../",
                f"""
    <section class="page-intro">
      <h1>{LABELS[name]}</h1>
      <p class="lede"><code>{name}</code></p>
    </section>
    <section class="section">
      <div class="table-wrap"><table id="strategy-seasons" data-strategy="{name}"></table></div>
    </section>
    <section class="section">
      <h2>Season PnL</h2>
      <canvas id="strategy-pnl-chart" height="120"></canvas>
    </section>
    <section class="section" id="strategy-viz-wrap" hidden>
      <h2>2025 equity</h2>
      <canvas id="strategy-equity-chart" height="120"></canvas>
      <h2>2025 fav vs dog</h2>
      <canvas id="strategy-fd-chart" height="100"></canvas>
      <h2>2025 by pick kind</h2>
      <canvas id="strategy-kind-chart" height="100"></canvas>
    </section>
""",
            ),
        )

    write_html(
        DOCS / "search" / "index.html",
        page(
            "A* Search",
            "search",
            "../",
            """
    <section class="page-intro">
      <h1>A* filter search</h1>
      <p class="lede">Discrete FilterConfig search over Reddit consensus knobs. Best config is a <strong>report artifact</strong> — not registered as a production strategy.</p>
    </section>
    <section class="section">
      <h2>Best config</h2>
      <pre id="astar-config" class="code-block"></pre>
      <div class="table-wrap"><table id="astar-metrics"></table></div>
    </section>
    <section class="section">
      <h2>Train vs search holdout vs blind</h2>
      <canvas id="astar-split-chart" height="120"></canvas>
      <p class="fineprint" id="astar-disclaimer"></p>
    </section>
""",
        ),
    )

    write_html(
        DOCS / "about.html",
        page(
            "About",
            "about",
            "",
            """
    <section class="page-intro">
      <h1>Methods</h1>
      <p class="lede">How these numbers were produced.</p>
    </section>
    <section class="section prose">
      <ul>
        <li><strong>Stake:</strong> $10 per settled bet.</li>
        <li><strong>Games:</strong> REG-only by default (matches multi-season backtest script).</li>
        <li><strong>Settlement:</strong> nflverse closing odds via the shared strategy runner.</li>
        <li><strong>Reddit strategies:</strong> pre-kickoff posts only, 7-day lookback; season post caches — no live refetch from this site.</li>
        <li><strong>A* search:</strong> train on completed seasons minus latest; search holdout = latest completed season; <em>marketing blind holdout (e.g. 2026 W1–W4) is never used as search h</em>.</li>
        <li><strong>Registry:</strong> A* best config is not promoted to <code>reddit_consensus_astar</code> while blind metrics remain weak.</li>
      </ul>
      <p>Rebuild site data: <code>python scripts/build_pages_data.py</code></p>
    </section>
""",
        ),
    )


def main() -> None:
    print("Building pages data…")
    meta = build_data()
    print(f"Wrote data for {meta['inventory_count']} catalog rows")
    print("Writing HTML…")
    build_html()
    print(f"Site ready under {DOCS}")


if __name__ == "__main__":
    main()
