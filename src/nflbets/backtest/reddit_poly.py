from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from nflbets.config import Settings, get_settings
from nflbets.ingest.nfl_stats import fetch_games_range
from nflbets.ingest.polymarket import PolymarketClient, normalize_team, parse_matchup

logger = logging.getLogger(__name__)

FINAL_STATUSES = {"STATUS_FINAL", "STATUS_FINAL_OVERTIME"}
ACTIONABLE_KINDS = ("ml", "spread", "team_mention")
# Preference order when ranking consensus rows for a moneyline proxy.
_KIND_PRIORITY = {"ml": 0, "spread": 1, "team_mention": 2}

# Reverse map abbrev -> common name tokens for post matching
_TEAM_NAME_TOKENS: dict[str, set[str]] = {}
for _alias, _abbr in {
    "cardinals": "ARI", "falcons": "ATL", "ravens": "BAL", "bills": "BUF",
    "panthers": "CAR", "bears": "CHI", "bengals": "CIN", "browns": "CLE",
    "cowboys": "DAL", "broncos": "DEN", "lions": "DET", "packers": "GB",
    "texans": "HOU", "colts": "IND", "jaguars": "JAX", "chiefs": "KC",
    "raiders": "LV", "chargers": "LAC", "rams": "LAR", "dolphins": "MIA",
    "vikings": "MIN", "patriots": "NE", "saints": "NO", "giants": "NYG",
    "jets": "NYJ", "eagles": "PHI", "steelers": "PIT", "49ers": "SF",
    "seahawks": "SEA", "buccaneers": "TB", "bucs": "TB", "titans": "TEN",
    "commanders": "WAS",
}.items():
    _TEAM_NAME_TOKENS.setdefault(_abbr, set()).add(_alias)


def _team_search_tokens(abbr: str) -> set[str]:
    toks = {abbr.lower()}
    toks |= _TEAM_NAME_TOKENS.get(abbr, set())
    return toks


@dataclass
class ActionablePick:
    team: str
    kind: str
    label: str
    key: str
    mentions: int
    weighted_score: float
    spread_line: float | None = None


@dataclass
class RedditPolyTrade:
    game_id: str
    kickoff: str | None
    home_team: str
    away_team: str
    pick_team: str
    pick_label: str
    pick_kind: str
    consensus_rank_in_game: int
    winner: str | None
    won: bool | None
    entry_price: float | None
    entry_source: str
    stake_usd: float
    pnl_usd: float | None
    market_question: str | None = None
    notes: str = ""


@dataclass
class RedditPolyBacktestResult:
    trades: list[RedditPolyTrade] = field(default_factory=list)
    skipped_games: int = 0
    stake_usd: float = 10.0
    assume_entry: float = 0.50
    polymarket_ok: bool = False
    pricing: str = "assumed_binary"
    notes: str = ""

    @property
    def decided(self) -> list[RedditPolyTrade]:
        return [t for t in self.trades if t.pnl_usd is not None]

    @property
    def wins(self) -> int:
        return sum(1 for t in self.decided if t.won is True)

    @property
    def losses(self) -> int:
        return sum(1 for t in self.decided if t.won is False)

    @property
    def total_pnl(self) -> float:
        return sum(t.pnl_usd or 0.0 for t in self.decided)

    def to_dict(self) -> dict[str, Any]:
        decided = self.decided
        graded = [t for t in self.trades if t.won is True or t.won is False]
        hit = (self.wins / len(graded)) if graded else None
        return {
            "trades": len(self.trades),
            "decided": len(decided),
            "wins": self.wins,
            "losses": self.losses,
            "hit_rate": hit,
            "total_pnl_usd": round(self.total_pnl, 4),
            "stake_usd": self.stake_usd,
            "assume_entry": self.assume_entry,
            "polymarket_ok": self.polymarket_ok,
            "pricing": self.pricing,
            "skipped_games": self.skipped_games,
            "notes": self.notes,
            "trade_rows": [asdict(t) for t in self.trades],
        }


def _parse_iso(ts: str | None) -> float | None:
    if not ts:
        return None
    raw = ts.replace("Z", "+00:00")
    try:
        return datetime.fromisoformat(raw).timestamp()
    except ValueError:
        return None


def actionable_from_consensus_row(row: Any) -> ActionablePick | None:
    """Map a consensus row to a Polymarket moneyline side (team to win)."""
    kind = getattr(row, "kind", None) or (row.get("kind") if isinstance(row, dict) else None)
    key = getattr(row, "key", None) or (row.get("key") if isinstance(row, dict) else None)
    label = getattr(row, "label", None) or (row.get("label") if isinstance(row, dict) else None)
    mentions = int(getattr(row, "mentions", None) or (row.get("mentions") if isinstance(row, dict) else 0) or 0)
    weighted = float(
        getattr(row, "weighted_score", None)
        or (row.get("weighted_score") if isinstance(row, dict) else 0)
        or 0
    )
    if not kind or not key:
        return None
    if kind not in ACTIONABLE_KINDS:
        return None
    parts = str(key).split(":")
    team = None
    if kind in {"ml", "spread", "team_mention"} and len(parts) >= 2:
        # keys: ml:CLE | spread:CLE:+12.5 | mention:CLE
        team = normalize_team(parts[1])
    if not team:
        return None
    spread_line = None
    if kind == "spread" and len(parts) >= 3:
        try:
            spread_line = float(parts[2])
        except ValueError:
            spread_line = None
    return ActionablePick(
        team=team,
        kind=str(kind),
        label=str(label or key),
        key=str(key),
        mentions=mentions,
        weighted_score=weighted,
        spread_line=spread_line,
    )


def top_actionable_pick(
    rows: list[Any],
    *,
    team_filter: set[str] | None = None,
) -> tuple[ActionablePick | None, int]:
    """
    Best moneyline-proxy pick from consensus.

    Prefer ml > spread > team_mention, then original consensus order within kind.
    """
    candidates: list[tuple[int, int, ActionablePick]] = []
    for idx, row in enumerate(rows):
        pick = actionable_from_consensus_row(row)
        if not pick:
            continue
        if team_filter and pick.team not in team_filter:
            continue
        candidates.append((_KIND_PRIORITY.get(pick.kind, 9), idx, pick))
    if not candidates:
        return None, 0
    candidates.sort(key=lambda x: (x[0], x[1]))
    best = candidates[0][2]
    # Rank among actionable rows in original consensus order
    rank = 0
    for row in rows:
        pick = actionable_from_consensus_row(row)
        if not pick:
            continue
        rank += 1
        if team_filter and pick.team not in team_filter:
            continue
        if pick.key == best.key:
            return best, rank
    return best, 1


def _game_winner(game: dict[str, Any]) -> str | None:
    if game.get("status") not in FINAL_STATUSES:
        return None
    hs, as_ = game.get("home_score"), game.get("away_score")
    if hs is None or as_ is None:
        return None
    if hs > as_:
        return game["home_team"]
    if as_ > hs:
        return game["away_team"]
    return None  # tie — rare


def _poly_pnl(*, won: bool, entry: float, stake: float) -> float:
    """Spend `stake` USD buying shares at `entry`; binary settles 0 or 1."""
    entry = min(max(entry, 0.01), 0.99)
    if won:
        shares = stake / entry
        return shares - stake
    return -stake


def _price_at_or_before(history: list[dict[str, Any]], as_of_ts: float | None) -> float | None:
    if not history:
        return None
    pts: list[tuple[float, float]] = []
    for h in history:
        t = h.get("t") or h.get("timestamp") or h.get("time")
        p = h.get("p") or h.get("price")
        try:
            ts = float(t)
            # ms → s
            if ts > 1e12:
                ts /= 1000.0
            price = float(p)
        except (TypeError, ValueError):
            continue
        pts.append((ts, price))
    if not pts:
        return None
    pts.sort()
    if as_of_ts is None:
        return pts[-1][1]
    eligible = [p for t, p in pts if t <= as_of_ts]
    return eligible[-1] if eligible else pts[0][1]


def _find_polymarket_entry(
    client: PolymarketClient,
    *,
    home: str,
    away: str,
    pick_team: str,
    as_of_ts: float | None,
) -> tuple[float | None, str | None, str]:
    """
    Return (entry_price, market_question, note).
    Prefers CLOB price history; falls back to Gamma outcome mid if present.
    """
    queries = [
        f"{away} {home}",
        f"{home} vs {away}",
        f"NFL {pick_team}",
    ]
    for q in queries:
        try:
            with client._client(timeout=25.0) as http:
                resp = http.get(
                    f"{client.gamma}/public-search",
                    params={"q": q, "limit_per_type": 10},
                )
                if resp.status_code >= 400:
                    continue
                payload = resp.json()
        except Exception as exc:  # noqa: BLE001
            logger.debug("Poly search failed for %s: %s", q, exc)
            continue

        for event in payload.get("events") or []:
            title = str(event.get("title") or "")
            for market in event.get("markets") or []:
                question = str(market.get("question") or title)
                blob = f"{question} {title}".lower()
                if any(x in blob for x in ("spread", "o/u", "over/under", "total", "yards")):
                    continue
                mh, ma = parse_matchup(question)
                if not mh or not ma:
                    mh, ma = parse_matchup(title)
                teams = {mh, ma} - {None}
                if teams and not {home, away}.issubset(teams) and pick_team not in teams:
                    # loose: require pick team mentioned
                    if pick_team.lower() not in blob and home.lower() not in blob:
                        continue

                token_id = _token_for_team(market, pick_team=pick_team, home=mh, away=ma)
                if not token_id:
                    continue
                hist = client.get_price_history(token_id, interval="1d")
                px = _price_at_or_before(hist, as_of_ts)
                if px is not None:
                    return px, question, "clob_history"
                # closed market outcome prices sometimes available
                raw_prices = market.get("outcomePrices")
                if isinstance(raw_prices, str):
                    try:
                        raw_prices = json.loads(raw_prices)
                    except json.JSONDecodeError:
                        raw_prices = None
                if isinstance(raw_prices, list) and raw_prices:
                    try:
                        # not a true entry — skip for PnL accuracy
                        pass
                    except (TypeError, ValueError):
                        pass
                mid = client.get_midpoint(token_id)
                if mid is not None:
                    return mid, question, "clob_mid"
    return None, None, "not_found"


def _token_for_team(
    market: dict[str, Any],
    *,
    pick_team: str,
    home: str | None,
    away: str | None,
) -> str | None:
    raw = market.get("clobTokenIds") or market.get("clob_token_ids")
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except json.JSONDecodeError:
            raw = [t.strip() for t in raw.split(",") if t.strip()]
    tokens = market.get("tokens") or []
    if tokens:
        for t in tokens:
            outcome = str(t.get("outcome") or "")
            tid = str(t.get("token_id") or t.get("tokenId") or "")
            ot = normalize_team(outcome)
            if ot == pick_team and tid:
                return tid
            if pick_team.lower() in outcome.lower() and tid:
                return tid
        # YES/NO fallback: YES = home when parse worked
        for t in tokens:
            outcome = str(t.get("outcome") or "").upper()
            tid = str(t.get("token_id") or t.get("tokenId") or "")
            if outcome in {"YES", "Y"} and home and pick_team == home and tid:
                return tid
            if outcome in {"NO", "N"} and home and pick_team != home and tid:
                return tid
    if isinstance(raw, list) and len(raw) >= 2:
        if home and pick_team == home:
            return str(raw[0])
        if away and pick_team == away:
            return str(raw[1])
        if pick_team == home:
            return str(raw[0])
        return str(raw[1])
    return None


def run_reddit_poly_backtest(
    posts: list[Any],
    *,
    days: int = 14,
    games: list[dict[str, Any]] | None = None,
    stake_usd: float = 10.0,
    assume_entry: float = 0.50,
    settings: Settings | None = None,
    use_polymarket: bool = False,
    use_nflverse: bool = True,
    nflverse_season: int | None = None,
    pre_kickoff_only: bool = True,
    post_lookback_days: int = 7,
) -> RedditPolyBacktestResult:
    """
    For each finished NFL game in the lookback window (or explicit `games` list):
      1. Build r/nflbets consensus from posts before kickoff that mention the game teams
      2. Take the #1 actionable pick (ml / spread / team mention)
      3. Settle with nflverse closing ML/spread odds (default) or legacy binary/Polymarket
    """
    from reddit_consensus.consensus import build_consensus
    from reddit_consensus.scrape import RedditPost

    from nflbets.ingest.nflverse_odds import (
        build_odds_index,
        games_as_records,
        lookup_game,
        settle_pick_nflverse,
    )

    settings = settings or get_settings()
    result = RedditPolyBacktestResult(stake_usd=stake_usd, assume_entry=assume_entry)
    result.pricing = "nflverse" if use_nflverse else "assumed_binary"

    # Normalize posts to RedditPost if dicts
    norm_posts: list[RedditPost] = []
    for p in posts:
        if isinstance(p, RedditPost):
            norm_posts.append(p)
        elif isinstance(p, dict):
            norm_posts.append(RedditPost(**{k: v for k, v in p.items() if k in RedditPost.__dataclass_fields__}))

    odds_index = build_odds_index() if use_nflverse else None

    if games is None and use_nflverse and nflverse_season is not None:
        games = games_as_records(season=nflverse_season)
    elif games is None:
        games = fetch_games_range(days=days)
    games = [g for g in games if g.get("status") in FINAL_STATUSES]
    if not games:
        result.notes = "No finished games found in lookback window."
        return result

    client = PolymarketClient(settings) if use_polymarket and not use_nflverse else None
    if client:
        try:
            ping = client.ping()
            result.polymarket_ok = bool(
                not ping.get("error")
                and (ping.get("gamma_status") or 500) < 400
                and (ping.get("clob_status") or 500) < 400
            )
        except Exception:  # noqa: BLE001
            result.polymarket_ok = False

    for game in games:
        home, away = game["home_team"], game["away_team"]
        kick_ts = _parse_iso(game.get("kickoff"))
        team_tokens = _team_search_tokens(home) | _team_search_tokens(away)

        relevant: list[RedditPost] = []
        lookback_start = (kick_ts - post_lookback_days * 86400) if kick_ts else None
        for post in norm_posts:
            if pre_kickoff_only and kick_ts and post.created_utc and post.created_utc > kick_ts:
                continue
            if lookback_start and post.created_utc and post.created_utc < lookback_start:
                continue
            blob = f"{post.title}\n{post.selftext}".lower()
            if any(tok in blob for tok in team_tokens):
                relevant.append(post)
                continue
            from reddit_consensus.extract import extract_picks

            picks = extract_picks(post.full_text())
            teams: set[str] = set()
            for pk in picks:
                parts = pk.key.split(":")
                if pk.kind in {"ml", "spread", "team_mention"} and len(parts) >= 2:
                    t = normalize_team(parts[1])
                    if t:
                        teams.add(t)
                if pk.kind == "matchup" and len(parts) >= 3:
                    a = normalize_team(parts[1])
                    b = normalize_team(parts[2])
                    if a:
                        teams.add(a)
                    if b:
                        teams.add(b)
            if teams & {home, away}:
                relevant.append(post)

        if not relevant:
            result.skipped_games += 1
            continue

        rows = build_consensus(relevant)
        pick, rank = top_actionable_pick(rows, team_filter={home, away})
        if not pick:
            pick, rank = top_actionable_pick(rows)
            if not pick or pick.team not in {home, away}:
                result.skipped_games += 1
                continue

        winner = _game_winner(game)
        entry: float | None = None
        entry_source = "assumed"
        question = None
        won: bool | None = None
        pnl: float | None = None

        nv_row = game.get("nflverse")
        if use_nflverse and nv_row is None and odds_index is not None:
            nv_row = lookup_game(
                away=away,
                home=home,
                gameday=game.get("gameday"),
                kickoff_iso=game.get("kickoff"),
                index=odds_index,
            )
        if use_nflverse and nv_row is not None:
            won, pnl, odds, entry_source = settle_pick_nflverse(
                nv_row,
                pick_team=pick.team,
                pick_kind=pick.kind,
                pick_line=pick.spread_line,
                home=home,
                away=away,
                stake=stake_usd,
            )
            entry = float(odds) if odds is not None else None
            if winner is None and nv_row.get("home_score") is not None:
                from nflbets.ingest.nflverse_odds import moneyline_winner

                winner = moneyline_winner(
                    int(nv_row["home_score"]),
                    int(nv_row["away_score"]),
                    home=home,
                    away=away,
                )
        else:
            won = (pick.team == winner) if winner else None
            if client and result.polymarket_ok:
                entry, question, entry_source = _find_polymarket_entry(
                    client,
                    home=home,
                    away=away,
                    pick_team=pick.team,
                    as_of_ts=kick_ts - 3600 if kick_ts else None,
                )
            if entry is None:
                entry = assume_entry
                entry_source = f"assumed:{assume_entry}"
            if won is not None:
                pnl = _poly_pnl(won=bool(won), entry=entry, stake=stake_usd)

        result.trades.append(
            RedditPolyTrade(
                game_id=str(game["game_id"]),
                kickoff=game.get("kickoff"),
                home_team=home,
                away_team=away,
                pick_team=pick.team,
                pick_label=pick.label,
                pick_kind=pick.kind,
                consensus_rank_in_game=rank or 1,
                winner=winner,
                won=won,
                entry_price=entry,
                entry_source=entry_source,
                stake_usd=stake_usd,
                pnl_usd=pnl,
                market_question=question,
                notes=f"from {len(relevant)} posts; consensus rows={len(rows)}",
            )
        )

    if use_nflverse:
        missing = sum(1 for t in result.trades if not str(t.entry_source).startswith("nflverse"))
        result.notes = (
            f"Settled {len(result.decided)} bets with nflverse closing ML/spread odds "
            f"({missing} without odds match)."
        )
    elif not result.polymarket_ok:
        result.notes = (
            "Polymarket unreachable — PnL uses assumed entry prices. "
            "Win/loss settled from ESPN finals."
        )
    else:
        assumed = sum(1 for t in result.trades if t.entry_source.startswith("assumed"))
        result.notes = (
            f"Settled {len(result.decided)} games via ESPN; "
            f"{len(result.trades) - assumed} priced from Polymarket, {assumed} assumed."
        )
    return result


def write_reddit_poly_report(
    result: RedditPolyBacktestResult,
    *,
    out_dir: Path | None = None,
) -> Path:
    settings = get_settings()
    out_dir = out_dir or (settings.data_dir / "processed")
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / "backtest_reddit_poly.json"
    path.write_text(json.dumps(result.to_dict(), indent=2), encoding="utf-8")
    return path
