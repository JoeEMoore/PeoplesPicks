from nflbets.config import Settings
from nflbets.db.schema import init_db
from nflbets.ingest.demo_data import seed_demo_markets
from nflbets.signals.edge import scan_edges


def test_demo_seed_and_scan(tmp_path, monkeypatch):
    monkeypatch.setenv("NFLBETS_DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setenv("NFLBETS_DATA_DIR", str(tmp_path))
    settings = Settings()
    settings.ensure_dirs()
    init_db(settings.db_path)
    seeded = seed_demo_markets(settings)
    assert seeded["markets"] == 3
    assert seeded["snapshots"] >= 6
    suggestions = scan_edges(settings, apply_sentiment=False)
    assert isinstance(suggestions, list)
    assert any(s.edge >= settings.min_edge for s in suggestions)
