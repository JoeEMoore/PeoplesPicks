from __future__ import annotations

import re
from dataclasses import dataclass

# Abbrev -> patterns for normalization
TEAM_ALIASES: dict[str, str] = {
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

ABBRS = {
    "ARI", "ATL", "BAL", "BUF", "CAR", "CHI", "CIN", "CLE", "DAL", "DEN",
    "DET", "GB", "HOU", "IND", "JAX", "KC", "LV", "LAC", "LAR", "MIA",
    "MIN", "NE", "NO", "NYG", "NYJ", "PHI", "PIT", "SF", "SEA", "TB",
    "TEN", "WAS",
}

ALIAS_PATTERN = re.compile(
    r"\b(" + "|".join(re.escape(k) for k in sorted(TEAM_ALIASES, key=len, reverse=True)) + r")\b",
    re.I,
)
SPREAD_PATTERN = re.compile(
    r"(?P<team>(?:[A-Z]{2,4}|" + "|".join(re.escape(k) for k in TEAM_ALIASES) + r"))"
    r"\s*(?P<line>[+-]\d+(?:\.\d+)?)\b",
    re.I,
)
TOTAL_PATTERN = re.compile(
    r"\b(?P<dir>over|under|o|u)\s*(?P<num>\d{2,3}(?:\.\d+)?)\b",
    re.I,
)
ML_PATTERN = re.compile(
    r"\b(?P<team>(?:[A-Z]{2,4}|" + "|".join(re.escape(k) for k in TEAM_ALIASES) + r"))"
    r"\s*(?:ML|moneyline|money line)\b",
    re.I,
)
TEAM_AT_TEAM = re.compile(
    r"\b(?P<away>[A-Z]{2,4}|" + "|".join(re.escape(k) for k in TEAM_ALIASES) + r")"
    r"\s*(?:@|vs\.?)\s*"
    r"(?P<home>[A-Z]{2,4}|" + "|".join(re.escape(k) for k in TEAM_ALIASES) + r")\b",
    re.I,
)


@dataclass(frozen=True)
class ExtractedPick:
    kind: str  # spread | ml | total | matchup
    label: str
    key: str


def normalize_team(token: str) -> str | None:
    t = token.strip()
    if t.upper() in ABBRS:
        return t.upper()
    return TEAM_ALIASES.get(t.lower())


def extract_picks(text: str) -> list[ExtractedPick]:
    if not text or text.strip() in {"[removed]", "[deleted]"}:
        return []
    picks: list[ExtractedPick] = []
    seen: set[str] = set()

    def add(kind: str, label: str, key: str) -> None:
        if key in seen:
            return
        seen.add(key)
        picks.append(ExtractedPick(kind=kind, label=label, key=key))

    for m in SPREAD_PATTERN.finditer(text):
        team = normalize_team(m.group("team"))
        line = m.group("line")
        if not team:
            continue
        add("spread", f"{team} {line}", f"spread:{team}:{line}")

    for m in ML_PATTERN.finditer(text):
        team = normalize_team(m.group("team"))
        if not team:
            continue
        add("ml", f"{team} ML", f"ml:{team}")

    for m in TOTAL_PATTERN.finditer(text):
        direction = m.group("dir").lower()
        direction = "over" if direction in {"over", "o"} else "under"
        num = m.group("num")
        add("total", f"{direction.title()} {num}", f"total:{direction}:{num}")

    for m in TEAM_AT_TEAM.finditer(text):
        away = normalize_team(m.group("away"))
        home = normalize_team(m.group("home"))
        if away and home:
            add("matchup", f"{away} @ {home}", f"matchup:{away}:{home}")

    # Fallback: bare team mentions in betting context
    lower = text.lower()
    if any(w in lower for w in ("pick", "picks", "bet", "parlay", "lock", "lean", "hammer")):
        for m in ALIAS_PATTERN.finditer(text):
            team = normalize_team(m.group(1))
            if team:
                add("team_mention", f"{team} (mentioned)", f"mention:{team}")

    return picks
