from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone
from typing import Any

import httpx

from nflbets.config import Settings, get_settings
from nflbets.db import get_connection

logger = logging.getLogger(__name__)

NFL_TEAM_ALIASES = {
    "arizona cardinals": "ARI",
    "cardinals": "ARI",
    "atlanta falcons": "ATL",
    "falcons": "ATL",
    "baltimore ravens": "BAL",
    "ravens": "BAL",
    "buffalo bills": "BUF",
    "bills": "BUF",
    "carolina panthers": "CAR",
    "panthers": "CAR",
    "chicago bears": "CHI",
    "bears": "CHI",
    "cincinnati bengals": "CIN",
    "bengals": "CIN",
    "cleveland browns": "CLE",
    "browns": "CLE",
    "dallas cowboys": "DAL",
    "cowboys": "DAL",
    "denver broncos": "DEN",
    "broncos": "DEN",
    "detroit lions": "DET",
    "lions": "DET",
    "green bay packers": "GB",
    "packers": "GB",
    "houston texans": "HOU",
    "texans": "HOU",
    "indianapolis colts": "IND",
    "colts": "IND",
    "jacksonville jaguars": "JAX",
    "jaguars": "JAX",
    "kansas city chiefs": "KC",
    "chiefs": "KC",
    "las vegas raiders": "LV",
    "raiders": "LV",
    "los angeles chargers": "LAC",
    "chargers": "LAC",
    "los angeles rams": "LAR",
    "rams": "LAR",
    "miami dolphins": "MIA",
    "dolphins": "MIA",
    "minnesota vikings": "MIN",
    "vikings": "MIN",
    "new england patriots": "NE",
    "patriots": "NE",
    "new orleans saints": "NO",
    "saints": "NO",
    "new york giants": "NYG",
    "giants": "NYG",
    "new york jets": "NYJ",
    "jets": "NYJ",
    "philadelphia eagles": "PHI",
    "eagles": "PHI",
    "pittsburgh steelers": "PIT",
    "steelers": "PIT",
    "san francisco 49ers": "SF",
    "49ers": "SF",
    "seattle seahawks": "SEA",
    "seahawks": "SEA",
    "tampa bay buccaneers": "TB",
    "buccaneers": "TB",
    "bucs": "TB",
    "tennessee titans": "TEN",
    "titans": "TEN",
    "washington commanders": "WAS",
    "commanders": "WAS",
}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def normalize_team(name: str | None) -> str | None:
    if not name:
        return None
    key = name.strip().lower()
    if key.upper() in {
        "ARI", "ATL", "BAL", "BUF", "CAR", "CHI", "CIN", "CLE", "DAL", "DEN",
        "DET", "GB", "HOU", "IND", "JAX", "KC", "LV", "LAC", "LAR", "MIA",
        "MIN", "NE", "NO", "NYG", "NYJ", "PHI", "PIT", "SF", "SEA", "TB",
        "TEN", "WAS",
    }:
        return key.upper()
    return NFL_TEAM_ALIASES.get(key)


def parse_matchup(question: str) -> tuple[str | None, str | None]:
    """Best-effort parse 'Team A vs Team B' / 'Team A vs. Team B' from question."""
    text = question or ""
    patterns = [
        r"(?i)(.+?)\s+vs\.?\s+(.+?)(?:\s*[?:].*)?$",
        r"(?i)(.+?)\s+@\s+(.+?)(?:\s*[?:].*)?$",
        r"(?i)will\s+the\s+(.+?)\s+beat\s+the\s+(.+?)(?:\?|$)",
    ]
    for pat in patterns:
        m = re.search(pat, text.strip())
        if m:
            a = normalize_team(m.group(1).strip(" ?."))
            b = normalize_team(m.group(2).strip(" ?."))
            if a and b:
                # For "A vs B" Polymarket NFL moneylines, treat second as home when "@" else unknown.
                if "@" in text.lower():
                    return b, a  # home, away
                return a, b
    return None, None


DEFAULT_HEADERS = {
    "User-Agent": "nflbets/0.1 (+personal-research; https://github.com/local/nflBets)",
    "Accept": "application/json",
}


class PolymarketClient:
    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self.gamma = self.settings.polymarket_gamma_url.rstrip("/")
        self.clob = self.settings.polymarket_clob_url.rstrip("/")

    def _client(self, timeout: float = 30.0) -> httpx.Client:
        return httpx.Client(timeout=timeout, headers=DEFAULT_HEADERS, follow_redirects=True)

    def ping(self) -> dict[str, Any]:
        out: dict[str, Any] = {"gamma_status": None, "clob_status": None, "error": None}
        try:
            with self._client(timeout=20.0) as client:
                out["gamma_status"] = client.get(f"{self.gamma}/sports").status_code
                out["clob_status"] = client.get(f"{self.clob}/ok").status_code
        except Exception as exc:  # noqa: BLE001
            out["error"] = str(exc)
        return out

    def list_sports(self) -> list[dict[str, Any]]:
        with self._client() as client:
            resp = client.get(f"{self.gamma}/sports")
            resp.raise_for_status()
            return resp.json()

    def _nfl_tag_ids(self) -> list[str]:
        sports = self.list_sports()
        tags: list[str] = []
        for sport in sports:
            code = str(sport.get("sport") or sport.get("slug") or "").upper()
            name = str(sport.get("name") or "").upper()
            if code in {"NFL", "FOOTBALL"} or "NFL" in name:
                raw = sport.get("tags") or sport.get("tag_id") or ""
                if isinstance(raw, list):
                    tags.extend(str(t) for t in raw)
                elif raw:
                    tags.extend(t.strip() for t in str(raw).split(",") if t.strip())
        return list(dict.fromkeys(tags))

    def fetch_nfl_markets(
        self,
        *,
        limit: int = 100,
        moneyline_only: bool = True,
        active_only: bool = True,
    ) -> list[dict[str, Any]]:
        """Fetch NFL-related markets via Gamma search/list endpoints."""
        markets: list[dict[str, Any]] = []
        with self._client(timeout=45.0) as client:
            # Primary: tag-based sports browse when available
            tag_ids = self._nfl_tag_ids()
            params_list: list[dict[str, Any]] = []
            if tag_ids:
                for tag in tag_ids[:3]:
                    params_list.append(
                        {
                            "tag_id": tag,
                            "limit": limit,
                            "active": str(active_only).lower(),
                            "closed": "false" if active_only else None,
                        }
                    )
            # Fallback / supplement: text search
            params_list.append(
                {
                    "limit": limit,
                    "active": str(active_only).lower(),
                    "closed": "false" if active_only else None,
                }
            )

            seen: set[str] = set()
            for params in params_list:
                clean = {k: v for k, v in params.items() if v is not None}
                # Try /markets then /public-search style
                for path in ("/markets", "/events"):
                    try:
                        resp = client.get(f"{self.gamma}{path}", params=clean)
                        if resp.status_code >= 400:
                            continue
                        payload = resp.json()
                    except Exception as exc:  # noqa: BLE001
                        logger.warning("Gamma %s failed: %s", path, exc)
                        continue
                    items = payload if isinstance(payload, list) else payload.get("data") or payload.get("markets") or []
                    if path == "/events":
                        expanded: list[dict[str, Any]] = []
                        for event in items:
                            for m in event.get("markets") or []:
                                merged = dict(m)
                                merged["_event"] = {
                                    "title": event.get("title"),
                                    "slug": event.get("slug"),
                                    "startTime": event.get("startTime") or event.get("start_date"),
                                }
                                if "nfl" in str(event.get("slug", "")).lower() or "nfl" in str(event.get("title", "")).lower() or "nfl" in str(event.get("seriesSlug", "")).lower():
                                    expanded.append(merged)
                                elif any("nfl" in str(t).lower() for t in (event.get("tags") or [])):
                                    expanded.append(merged)
                        items = expanded
                    for m in items:
                        cid = str(m.get("conditionId") or m.get("condition_id") or m.get("id") or "")
                        q = str(m.get("question") or m.get("title") or "")
                        slug = str(m.get("slug") or "")
                        blob = f"{q} {slug}".lower()
                        if "nfl" not in blob and path == "/markets":
                            # Keep if sportsMarketType present and looks like team matchup
                            if not re.search(r"vs\.?|@", q, re.I):
                                continue
                        if not cid or cid in seen:
                            continue
                        smt = str(m.get("sportsMarketType") or m.get("sports_market_type") or "").upper()
                        if moneyline_only and smt and smt not in {"MONEYLINE", "ML", ""}:
                            continue
                        if moneyline_only and smt == "" and any(
                            x in blob for x in ("spread", "o/u", "over/under", "total", "yards", "touchdown")
                        ):
                            continue
                        seen.add(cid)
                        markets.append(m)
            # Explicit NFL public search if still empty
            if not markets:
                try:
                    resp = client.get(
                        f"{self.gamma}/public-search",
                        params={"q": "NFL", "limit_per_type": limit},
                    )
                    if resp.status_code < 400:
                        payload = resp.json()
                        for event in payload.get("events") or []:
                            for m in event.get("markets") or []:
                                cid = str(m.get("conditionId") or m.get("id") or "")
                                if cid and cid not in seen:
                                    seen.add(cid)
                                    m["_event"] = {
                                        "title": event.get("title"),
                                        "slug": event.get("slug"),
                                        "startTime": event.get("startTime"),
                                    }
                                    markets.append(m)
                except Exception as exc:  # noqa: BLE001
                    logger.warning("public-search failed: %s", exc)
        return markets

    def get_book(self, token_id: str) -> dict[str, Any]:
        with self._client() as client:
            resp = client.get(f"{self.clob}/book", params={"token_id": token_id})
            resp.raise_for_status()
            return resp.json()

    def get_midpoint(self, token_id: str) -> float | None:
        with self._client(timeout=20.0) as client:
            resp = client.get(f"{self.clob}/midpoint", params={"token_id": token_id})
            if resp.status_code >= 400:
                return None
            data = resp.json()
            mid = data.get("mid") if isinstance(data, dict) else data
            try:
                return float(mid)
            except (TypeError, ValueError):
                return None

    def get_price_history(self, token_id: str, interval: str = "1d") -> list[dict[str, Any]]:
        with self._client(timeout=45.0) as client:
            resp = client.get(
                f"{self.clob}/prices-history",
                params={"market": token_id, "interval": interval},
            )
            if resp.status_code >= 400:
                return []
            data = resp.json()
            return data.get("history") or data if isinstance(data, dict) else data


def _token_ids(market: dict[str, Any]) -> tuple[str | None, str | None]:
    raw = market.get("clobTokenIds") or market.get("clob_token_ids")
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except json.JSONDecodeError:
            raw = [t.strip() for t in raw.split(",") if t.strip()]
    if isinstance(raw, list) and len(raw) >= 2:
        return str(raw[0]), str(raw[1])
    tokens = market.get("tokens") or []
    yes_id = no_id = None
    for t in tokens:
        outcome = str(t.get("outcome") or "").upper()
        tid = str(t.get("token_id") or t.get("tokenId") or "")
        if outcome in {"YES", "Y"}:
            yes_id = tid
        elif outcome in {"NO", "N"}:
            no_id = tid
    return yes_id, no_id


def upsert_markets(markets: list[dict[str, Any]], settings: Settings | None = None) -> int:
    settings = settings or get_settings()
    now = utc_now()
    count = 0
    with get_connection(settings) as conn:
        for m in markets:
            cid = str(m.get("conditionId") or m.get("condition_id") or m.get("id") or "")
            if not cid:
                continue
            question = str(m.get("question") or m.get("title") or "")
            event = m.get("_event") or {}
            home, away = parse_matchup(question)
            if not home:
                home, away = parse_matchup(str(event.get("title") or ""))
            yes_id, no_id = _token_ids(m)
            game_start = (
                m.get("gameStartTime")
                or m.get("game_start_time")
                or event.get("startTime")
                or m.get("endDate")
            )
            smt = str(m.get("sportsMarketType") or m.get("sports_market_type") or "MONEYLINE")
            conn.execute(
                """
                INSERT INTO markets (
                    condition_id, slug, question, sport, market_type,
                    home_team, away_team, game_start_time, yes_token_id, no_token_id,
                    active, closed, raw_json, updated_at
                ) VALUES (?, ?, ?, 'NFL', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(condition_id) DO UPDATE SET
                    slug=excluded.slug,
                    question=excluded.question,
                    market_type=excluded.market_type,
                    home_team=excluded.home_team,
                    away_team=excluded.away_team,
                    game_start_time=excluded.game_start_time,
                    yes_token_id=excluded.yes_token_id,
                    no_token_id=excluded.no_token_id,
                    active=excluded.active,
                    closed=excluded.closed,
                    raw_json=excluded.raw_json,
                    updated_at=excluded.updated_at
                """,
                (
                    cid,
                    m.get("slug"),
                    question,
                    smt.upper() or "MONEYLINE",
                    home,
                    away,
                    str(game_start) if game_start else None,
                    yes_id,
                    no_id,
                    1 if m.get("active", True) else 0,
                    1 if m.get("closed") else 0,
                    json.dumps(m),
                    now,
                ),
            )
            count += 1
    return count


def _book_levels(book: dict[str, Any], key: str) -> list[tuple[float, float]]:
    levels = book.get(key) or []
    out: list[tuple[float, float]] = []
    for lvl in levels:
        try:
            price = float(lvl.get("price"))
            size = float(lvl.get("size"))
            out.append((price, size))
        except (TypeError, ValueError, AttributeError):
            continue
    return out


def snapshot_market_books(settings: Settings | None = None, limit: int | None = None) -> int:
    settings = settings or get_settings()
    client = PolymarketClient(settings)
    now = utc_now()
    saved = 0
    with get_connection(settings) as conn:
        rows = conn.execute(
            """
            SELECT condition_id, yes_token_id, no_token_id
            FROM markets
            WHERE active=1 AND closed=0 AND yes_token_id IS NOT NULL
            ORDER BY updated_at DESC
            """
        ).fetchall()
        if limit:
            rows = rows[:limit]
        for row in rows:
            for side, token_id in (("YES", row["yes_token_id"]), ("NO", row["no_token_id"])):
                if not token_id:
                    continue
                try:
                    book = client.get_book(token_id)
                except Exception as exc:  # noqa: BLE001
                    logger.warning("book fetch failed %s: %s", token_id, exc)
                    continue
                bids = _book_levels(book, "bids")
                asks = _book_levels(book, "asks")
                best_bid = max((p for p, _ in bids), default=None)
                best_ask = min((p for p, _ in asks), default=None)
                mid = None
                if best_bid is not None and best_ask is not None:
                    mid = (best_bid + best_ask) / 2
                else:
                    mid = client.get_midpoint(token_id)
                bid_depth = sum(s for _, s in bids[:5])
                ask_depth = sum(s for _, s in asks[:5])
                last_trade = book.get("last_trade_price")
                try:
                    last_trade_f = float(last_trade) if last_trade is not None else None
                except (TypeError, ValueError):
                    last_trade_f = None
                conn.execute(
                    """
                    INSERT INTO snapshots (
                        condition_id, token_id, side, best_bid, best_ask, mid,
                        bid_depth, ask_depth, last_trade_price, volume, captured_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        row["condition_id"],
                        token_id,
                        side,
                        best_bid,
                        best_ask,
                        mid,
                        bid_depth,
                        ask_depth,
                        last_trade_f,
                        None,
                        now,
                    ),
                )
                saved += 1
    return saved


def list_stored_markets(settings: Settings | None = None) -> list[dict[str, Any]]:
    settings = settings or get_settings()
    with get_connection(settings) as conn:
        rows = conn.execute(
            """
            SELECT condition_id, slug, question, market_type, home_team, away_team,
                   game_start_time, yes_token_id, no_token_id, active, closed, updated_at
            FROM markets
            ORDER BY game_start_time IS NULL, game_start_time, updated_at DESC
            """
        ).fetchall()
        return [dict(r) for r in rows]


def sync_nfl_markets(settings: Settings | None = None, snapshot: bool = True) -> dict[str, int]:
    settings = settings or get_settings()
    client = PolymarketClient(settings)
    markets = client.fetch_nfl_markets()
    n_markets = upsert_markets(markets, settings)
    n_snaps = snapshot_market_books(settings) if snapshot else 0
    return {"markets": n_markets, "snapshots": n_snaps}
