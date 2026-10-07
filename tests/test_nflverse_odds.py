from nflbets.ingest.nflverse_odds import (
    american_profit,
    spread_result,
    to_nflverse_team,
)


def test_team_alias_lar():
    assert to_nflverse_team("LAR") == "LA"


def test_american_profit_negative_odds():
    assert abs(american_profit(stake=10, odds=-110, won=True) - (10 * 100 / 110)) < 1e-6
    assert american_profit(stake=10, odds=-110, won=False) == -10


def test_spread_home_dog_covers():
    # CLE home +12.5, loses by 3 → still covers
    assert spread_result(
        home_score=24,
        away_score=27,
        pick_team="CLE",
        home="CLE",
        away="PIT",
        pick_line=12.5,
    )


def test_spread_away_fav_fails():
    # TB -1.5 away, wins by 1 → no cover
    assert spread_result(
        home_score=20,
        away_score=21,
        pick_team="TB",
        home="ATL",
        away="TB",
        pick_line=-1.5,
    ) is False
