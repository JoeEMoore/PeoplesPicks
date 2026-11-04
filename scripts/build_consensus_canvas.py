"""Generate canvases/reddit-consensus-breakdown.canvas.tsx from backtest JSON."""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
BACKTEST = ROOT / "data" / "processed" / "strategies" / "backtest_reddit_consensus.json"
CANVAS = (
    Path.home()
    / ".cursor"
    / "projects"
    / "c-Users-ashke-OneDrive-Desktop-nflBets"
    / "canvases"
    / "reddit-consensus-breakdown.canvas.tsx"
)

TEMPLATE = r'''import {
  BarChart,
  Button,
  Callout,
  Card,
  CardBody,
  CardHeader,
  Divider,
  Grid,
  H1,
  H2,
  Row,
  Stack,
  Stat,
  Table,
  Text,
  useMemo,
  useState,
} from "cursor/canvas";

const DATA = __DATA__ as const;

function money(n: number): string {
  return (n >= 0 ? "+" : "") + "$" + n.toFixed(2);
}
function pct(n: number | null | undefined): string {
  if (n == null) return "—";
  return (n * 100).toFixed(1) + "%";
}

const KIND_ORDER = ["spread", "team_mention", "ml"] as const;
const ODDS_ORDER = [
  "big_dog (>+150)",
  "dog (+100..+150)",
  "fav (-150..-100)",
  "big_fav (<-150)",
  "unknown",
] as const;

export default function RedditConsensusBreakdown() {
  const [kindFilter, setKindFilter] = useState<string>("all");

  const kindChart = useMemo(
    () =>
      KIND_ORDER.filter((k) => k in DATA.by_kind).map((k) => ({
        label: k,
        value: DATA.by_kind[k as keyof typeof DATA.by_kind].pnl,
      })),
    [],
  );

  const oddsChart = useMemo(
    () =>
      ODDS_ORDER.filter((k) => k in DATA.by_odds).map((k) => ({
        label: k.replace(/ \([^)]*\)/, ""),
        value: DATA.by_odds[k as keyof typeof DATA.by_odds].pnl,
      })),
    [],
  );

  const weekChart = useMemo(
    () =>
      Object.keys(DATA.by_week)
        .sort()
        .map((w) => ({
          label: w,
          value: DATA.by_week[w as keyof typeof DATA.by_week].pnl,
        })),
    [],
  );

  const kindRows = KIND_ORDER.filter((k) => k in DATA.by_kind).map((k) => {
    const s = DATA.by_kind[k as keyof typeof DATA.by_kind];
    return [k, String(s.bets), s.w + "-" + s.l, pct(s.hit), money(s.pnl), pct(s.roi)];
  });

  const oddsRows = ODDS_ORDER.filter((k) => k in DATA.by_odds).map((k) => {
    const s = DATA.by_odds[k as keyof typeof DATA.by_odds];
    return [k, String(s.bets), s.w + "-" + s.l, pct(s.hit), money(s.pnl), pct(s.roi)];
  });

  const kindSideRows = Object.entries(DATA.kind_side)
    .sort((a, b) => b[1].pnl - a[1].pnl)
    .map(([key, s]) => {
      const [kind, side] = key.split("|");
      return [kind, side, String(s.bets), s.w + "-" + s.l, pct(s.hit), money(s.pnl)];
    });

  const filteredTrades = useMemo(() => {
    const rows = DATA.trades.filter((t) => kindFilter === "all" || t.kind === kindFilter);
    return rows.map((t) => ({
      cells: [
        t.game,
        t.pick,
        t.kind,
        t.side,
        t.odds == null ? "—" : String(t.odds),
        t.result,
        money(t.pnl),
      ],
      tone:
        t.pnl > 0 ? ("success" as const) : t.pnl < 0 ? ("danger" as const) : undefined,
    }));
  }, [kindFilter]);

  return (
    <Stack gap={20}>
      <Stack gap={6}>
        <H1>reddit_consensus — bet breakdown</H1>
        <Text tone="secondary">
          Season 2025 · merged r/nflbets + NFL-filtered r/sportsbook · $10/bet · nflverse
          settlement
        </Text>
      </Stack>

      <Grid columns={4} gap={12}>
        <Stat value={money(DATA.total_pnl)} label="Total P&L" tone="success" />
        <Stat value={String(DATA.bets)} label="Settled bets" />
        <Stat value={DATA.wins + "-" + DATA.losses} label="Win-Loss" />
        <Stat value={pct(DATA.hit)} label="Hit rate" />
      </Grid>

      <Callout tone="info" title="Where the money came from">
        Spreads drove the edge: +$97.17 on 118 bets (56.9% hit). Explicit MLs (−$12.48) and
        bare team mentions (−$6.98) were roughly flat-to-negative. Dogs and light favorites
        helped; big favorites (&lt;−150) lost −$113.78 despite a 64% hit rate.
      </Callout>

      <H2>P&L by pick category</H2>
      <Text tone="secondary" size="small">
        Source: backtest_reddit_consensus.json · category = pick_kind from consensus extractor
      </Text>
      <Grid columns={2} gap={16}>
        <Card>
          <CardHeader>P&L by pick kind ($)</CardHeader>
          <CardBody>
            <BarChart
              categories={kindChart.map((d) => d.label)}
              series={[{ name: "P&L ($)", data: kindChart.map((d) => d.value) }]}
              height={220}
              beginAtZero={false}
            />
          </CardBody>
        </Card>
        <Card>
          <CardHeader>Category scorecard</CardHeader>
          <CardBody>
            <Table
              headers={["Kind", "Bets", "W-L", "Hit", "P&L", "ROI"]}
              rows={kindRows}
              rowTone={kindRows.map((r) =>
                String(r[4]).startsWith("+") ? "success" : "danger",
              )}
            />
          </CardBody>
        </Card>
      </Grid>

      <H2>P&L by closing price bucket</H2>
      <Text tone="secondary" size="small">
        American odds at settlement (nflverse). Spreads use ATS juice; ML/mentions use ML
        price.
      </Text>
      <Grid columns={2} gap={16}>
        <Card>
          <CardHeader>P&L by odds bucket ($)</CardHeader>
          <CardBody>
            <BarChart
              categories={oddsChart.map((d) => d.label)}
              series={[{ name: "P&L ($)", data: oddsChart.map((d) => d.value) }]}
              height={220}
              beginAtZero={false}
            />
          </CardBody>
        </Card>
        <Card>
          <CardHeader>Odds bucket scorecard</CardHeader>
          <CardBody>
            <Table
              headers={["Bucket", "Bets", "W-L", "Hit", "P&L", "ROI"]}
              rows={oddsRows}
              rowTone={oddsRows.map((r) =>
                String(r[4]).startsWith("+")
                  ? "success"
                  : String(r[4]).startsWith("-")
                    ? "danger"
                    : undefined,
              )}
            />
          </CardBody>
        </Card>
      </Grid>

      <H2>Kind × home/away</H2>
      <Table
        headers={["Kind", "Side", "Bets", "W-L", "Hit", "P&L"]}
        rows={kindSideRows}
        rowTone={kindSideRows.map((r) =>
          String(r[5]).startsWith("+") ? "success" : "danger",
        )}
      />

      <H2>Weekly P&L</H2>
      <Text tone="secondary" size="small">
        NFL week from game_id · season total P&L = +$77.72
      </Text>
      <Card>
        <CardHeader>P&L by NFL week ($)</CardHeader>
        <CardBody>
          <BarChart
            categories={weekChart.map((d) => d.label)}
            series={[{ name: "P&L ($)", data: weekChart.map((d) => d.value) }]}
            height={240}
            beginAtZero={false}
          />
        </CardBody>
      </Card>

      <Divider />

      <Row gap={8} align="center" justify="space-between" wrap>
        <H2>All settled bets</H2>
        <Row gap={6} wrap>
          <Button
            variant={kindFilter === "all" ? "primary" : "ghost"}
            onClick={() => setKindFilter("all")}
          >
            all ({DATA.bets})
          </Button>
          {KIND_ORDER.map((k) => (
            <Button
              key={k}
              variant={kindFilter === k ? "primary" : "ghost"}
              onClick={() => setKindFilter(k)}
            >
              {k} ({DATA.by_kind[k as keyof typeof DATA.by_kind].bets})
            </Button>
          ))}
        </Row>
      </Row>
      <Text tone="secondary" size="small">
        Showing {filteredTrades.length} bets · green/red = positive/negative P&L
      </Text>
      <Table
        headers={["Game", "Pick", "Kind", "Side", "Odds", "Result", "P&L"]}
        rows={filteredTrades.map((r) => r.cells)}
        rowTone={filteredTrades.map((r) => r.tone)}
      />
    </Stack>
  );
}
'''


def pack(g: pd.DataFrame) -> dict:
    w = int((g["won"] == True).sum())  # noqa: E712
    l = int((g["won"] == False).sum())  # noqa: E712
    graded = w + l
    pnl = float(g["pnl_usd"].sum())
    staked = float(g["stake_usd"].sum())
    return {
        "bets": int(len(g)),
        "w": w,
        "l": l,
        "hit": round(w / graded, 4) if graded else None,
        "pnl": round(pnl, 2),
        "roi": round(pnl / staked, 4) if staked else None,
    }


def main() -> None:
    d = json.loads(BACKTEST.read_text(encoding="utf-8"))
    df = pd.DataFrame(d["trade_rows"])
    dec = df[df["pnl_usd"].notna()].copy()
    dec["side"] = (dec["pick_team"] == dec["home_team"]).map({True: "home", False: "away"})

    def price_bucket(x):
        if pd.isna(x):
            return "unknown"
        if x < -150:
            return "big_fav (<-150)"
        if x < 0:
            return "fav (-150..-100)"
        if x <= 150:
            return "dog (+100..+150)"
        return "big_dog (>+150)"

    dec["odds_bucket"] = dec["entry_price"].map(price_bucket)
    dec["week"] = dec["game_id"].astype(str).str.split("_").str[1]

    trades = []
    for _, r in dec.sort_values(["kickoff", "game_id"]).iterrows():
        trades.append(
            {
                "game": str(r["game_id"]),
                "pick": str(r["pick_label"]),
                "kind": str(r["pick_kind"]),
                "side": str(r["side"]),
                "odds": None if pd.isna(r["entry_price"]) else round(float(r["entry_price"]), 1),
                "result": "W" if r["won"] is True else ("L" if r["won"] is False else "P"),
                "pnl": round(float(r["pnl_usd"]), 2),
            }
        )

    data = {
        "total_pnl": round(float(dec["pnl_usd"].sum()), 2),
        "bets": len(dec),
        "wins": int((dec["won"] == True).sum()),  # noqa: E712
        "losses": int((dec["won"] == False).sum()),  # noqa: E712
        "hit": round(
            float(
                (dec["won"] == True).sum()  # noqa: E712
                / ((dec["won"] == True) | (dec["won"] == False)).sum()  # noqa: E712
            ),
            4,
        ),
        "by_kind": {k: pack(g) for k, g in dec.groupby("pick_kind")},
        "by_side": {k: pack(g) for k, g in dec.groupby("side")},
        "by_odds": {k: pack(g) for k, g in dec.groupby("odds_bucket")},
        "by_week": {k: pack(g) for k, g in dec.groupby("week")},
        "kind_side": {
            f"{a}|{b}": pack(g) for (a, b), g in dec.groupby(["pick_kind", "side"])
        },
        "trades": trades,
    }

    src = TEMPLATE.replace("__DATA__", json.dumps(data, separators=(",", ":")))
    CANVAS.parent.mkdir(parents=True, exist_ok=True)
    CANVAS.write_text(src, encoding="utf-8")
    print(f"Wrote {CANVAS} ({CANVAS.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
