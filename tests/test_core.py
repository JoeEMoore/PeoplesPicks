from nflbets.ingest.polymarket import normalize_team, parse_matchup
from nflbets.model.fair_odds import expected_score, predict_home_win_prob
from nflbets.ingest.twitter import score_texts
from nflbets.backtest.harness import _equity_drawdown
from nflbets.config import get_settings
from nflbets.db.schema import init_db
from nflbets.signals.edge import compute_exits


def test_normalize_team():
    assert normalize_team("Kansas City Chiefs") == "KC"
    assert normalize_team("kc") == "KC"


def test_parse_matchup():
    home, away = parse_matchup("Buffalo Bills vs Kansas City Chiefs")
    assert home in {"BUF", "KC"}
    assert away in {"BUF", "KC"}
    assert home != away


def test_expected_score_symmetric():
    assert abs(expected_score(1500, 1500) - 0.5) < 1e-9


def test_predict_bounds(tmp_path, monkeypatch):
    db = tmp_path / "t.db"
    monkeypatch.setenv("NFLBETS_DB_PATH", str(db))
    monkeypatch.setenv("NFLBETS_DATA_DIR", str(tmp_path))
    from nflbets import config

    settings = config.Settings()
    settings.ensure_dirs()
    init_db(settings.db_path)
    pred = predict_home_win_prob("KC", "BUF", settings=settings)
    assert 0 < pred["p_home"] < 1


def test_score_texts_boost():
    scored = score_texts(["Chiefs are a lock to win", "easy smash play"])
    assert scored["action"] in {"boost", "neutral"}


def test_equity_drawdown():
    assert _equity_drawdown([1, -2, 0.5]) >= 0


def test_compute_exits():
    settings = get_settings()
    entry_ask = 0.55
    target, stop, time_stop = compute_exits(
        fair_prob=0.62,
        entry_ask=entry_ask,
        game_start=None,
        settings=settings,
    )
    assert target > entry_ask
    assert stop < entry_ask
    assert time_stop
