from __future__ import annotations

from pathlib import Path

SUBREDDIT = "nflbets"
DEFAULT_DAYS = 14
USER_AGENT = "nflbets-reddit-consensus/0.1 (personal research)"

ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"
RAW_DIR = DATA_DIR / "raw"
PROCESSED_DIR = DATA_DIR / "processed"
