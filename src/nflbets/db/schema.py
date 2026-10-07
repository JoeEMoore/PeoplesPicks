from __future__ import annotations

import sqlite3
from pathlib import Path

SCHEMA_SQL = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS markets (
    condition_id TEXT PRIMARY KEY,
    slug TEXT,
    question TEXT,
    sport TEXT,
    market_type TEXT,
    home_team TEXT,
    away_team TEXT,
    game_start_time TEXT,
    yes_token_id TEXT,
    no_token_id TEXT,
    active INTEGER DEFAULT 1,
    closed INTEGER DEFAULT 0,
    raw_json TEXT,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    condition_id TEXT NOT NULL,
    token_id TEXT NOT NULL,
    side TEXT NOT NULL,
    best_bid REAL,
    best_ask REAL,
    mid REAL,
    bid_depth REAL,
    ask_depth REAL,
    last_trade_price REAL,
    volume REAL,
    captured_at TEXT NOT NULL,
    FOREIGN KEY (condition_id) REFERENCES markets(condition_id)
);

CREATE INDEX IF NOT EXISTS idx_snapshots_market_time
    ON snapshots(condition_id, captured_at);
CREATE INDEX IF NOT EXISTS idx_snapshots_token_time
    ON snapshots(token_id, captured_at);

CREATE TABLE IF NOT EXISTS team_ratings (
    team TEXT PRIMARY KEY,
    elo REAL NOT NULL,
    games_played INTEGER DEFAULT 0,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS games (
    game_id TEXT PRIMARY KEY,
    season INTEGER,
    week INTEGER,
    home_team TEXT NOT NULL,
    away_team TEXT NOT NULL,
    home_score INTEGER,
    away_score INTEGER,
    kickoff TEXT,
    status TEXT,
    raw_json TEXT,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS model_predictions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    game_id TEXT,
    condition_id TEXT,
    home_team TEXT,
    away_team TEXT,
    p_home REAL NOT NULL,
    features_json TEXT,
    model_version TEXT NOT NULL,
    as_of TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS signals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    condition_id TEXT NOT NULL,
    token_id TEXT NOT NULL,
    side TEXT NOT NULL,
    entry_ask REAL NOT NULL,
    fair_prob REAL NOT NULL,
    edge REAL NOT NULL,
    target_sell REAL,
    stop_price REAL,
    time_stop TEXT,
    size_cap_usd REAL,
    rationale TEXT,
    sentiment_score REAL,
    sentiment_action TEXT,
    created_at TEXT NOT NULL,
    FOREIGN KEY (condition_id) REFERENCES markets(condition_id)
);

CREATE TABLE IF NOT EXISTS paper_trades (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    signal_id INTEGER,
    condition_id TEXT NOT NULL,
    token_id TEXT NOT NULL,
    side TEXT NOT NULL,
    entry_price REAL NOT NULL,
    shares REAL NOT NULL,
    cost_usd REAL NOT NULL,
    target_sell REAL,
    stop_price REAL,
    time_stop TEXT,
    status TEXT NOT NULL,
    exit_price REAL,
    exit_reason TEXT,
    pnl_usd REAL,
    opened_at TEXT NOT NULL,
    closed_at TEXT,
    FOREIGN KEY (signal_id) REFERENCES signals(id)
);

CREATE TABLE IF NOT EXISTS resolutions (
    condition_id TEXT PRIMARY KEY,
    winning_side TEXT,
    resolved_at TEXT,
    raw_json TEXT
);

CREATE TABLE IF NOT EXISTS twitter_snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    query TEXT NOT NULL,
    home_team TEXT,
    away_team TEXT,
    pos_count INTEGER,
    neg_count INTEGER,
    neu_count INTEGER,
    skew REAL,
    sample_json TEXT,
    captured_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS live_orders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    condition_id TEXT,
    token_id TEXT,
    side TEXT,
    price REAL,
    size REAL,
    status TEXT,
    external_id TEXT,
    created_at TEXT NOT NULL,
    raw_json TEXT
);
"""


def connect(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db(db_path: Path) -> None:
    with connect(db_path) as conn:
        conn.executescript(SCHEMA_SQL)
        conn.commit()
