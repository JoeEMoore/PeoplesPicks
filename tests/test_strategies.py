from types import SimpleNamespace

from nflbets.strategies._reddit_common import actionable_from_row, top_actionable
from nflbets.strategies._reddit_sentiment import (
    build_sentiment_spread_consensus,
    filter_sentiment_rows,
    iter_scored_spreads,
    polarity_for_span,
)
from nflbets.strategies.closing_favorite.strategy import _closing_favorite
from nflbets.strategies.registry import available, get
from reddit_consensus.consensus import ConsensusRow
from reddit_consensus.extract import SPREAD_PATTERN


def test_registry_lists_builtins():
    names = available()
    assert "reddit_consensus" in names
    assert "reddit_consensus_no_big_fav" in names
    assert "reddit_consensus_no_extremes" in names
    assert "reddit_spread_sentiment" in names
    assert "closing_favorite" in names
    assert "home_ml" in names
    s = get("home_ml")
    assert s.name == "home_ml"
    assert get("reddit_spread_sentiment").name == "reddit_spread_sentiment"


def test_no_big_fav_skips_short_moneyline():
    from nflbets.strategies.base import StrategyPick
    from nflbets.strategies.reddit_consensus_no_big_fav.strategy import (
        _settlement_american_odds,
    )

    game = {
        "home_team": "KC",
        "away_team": "DEN",
        "nflverse": {"home_moneyline": -280.0, "away_moneyline": 230.0},
    }
    chalk = StrategyPick(pick_team="KC", market="ml", label="KC ML")
    dog = StrategyPick(pick_team="DEN", market="ml", label="DEN ML")
    assert _settlement_american_odds(game, chalk) == -280.0
    assert _settlement_american_odds(game, dog) == 230.0


def test_reddit_spread_only_filters_kinds():
    rows = [
        ConsensusRow("total:over:28.5", "total", "Over 28.5", 3, 9.0, 3, 0, []),
        ConsensusRow("mention:CLE", "team_mention", "CLE (mentioned)", 5, 10.0, 5, 0, []),
        ConsensusRow("spread:PIT:-3", "spread", "PIT -3", 1, 2.0, 1, 0, []),
    ]
    pick = top_actionable(rows, team_filter={"PIT", "CLE"}, allowed_kinds={"spread"})
    assert pick is not None
    assert pick.pick_team == "PIT"
    assert pick.market == "spread"
    assert pick.line == -3.0


def test_actionable_maps_spread():
    row = ConsensusRow(
        key="spread:CLE:+12.5",
        kind="spread",
        label="CLE +12.5",
        mentions=2,
        weighted_score=5.0,
        post_hits=2,
        comment_hits=0,
        example_posts=[],
    )
    pick = actionable_from_row(row)
    assert pick is not None
    assert pick.pick_team == "CLE"
    assert pick.line == 12.5


def test_closing_favorite_picks_lower_american_odds():
    nv = {"home_moneyline": -150.0, "away_moneyline": 130.0}
    pick = _closing_favorite(nv, home="PHI", away="DAL")
    assert pick is not None
    assert pick.pick_team == "PHI"
    assert pick.market == "ml"


def _span(text: str, needle: str) -> tuple[int, int]:
    m = SPREAD_PATTERN.search(text)
    assert m is not None, f"no spread in {text!r}"
    assert needle in m.group(0)
    return m.start(), m.end()


def test_polarity_endorse_and_negate_windows():
    endorse = "Lock me in on KC -3 tonight"
    s, e = _span(endorse, "KC")
    assert polarity_for_span(endorse, s, e) == "endorse"

    negate = "Fade KC -3 this is a trap"
    s, e = _span(negate, "KC")
    assert polarity_for_span(negate, s, e) == "negate"

    neutral = "Line moved to KC -3 after the report"
    s, e = _span(neutral, "KC")
    assert polarity_for_span(neutral, s, e) == "neutral"


def test_iter_scored_spreads_skips_neutral_and_flips_negate():
    endorsed = iter_scored_spreads("Taking BUF +3.5 as my lean", weight=2.0)
    assert len(endorsed) == 1
    key, label, signed, polarity = endorsed[0]
    assert key == "spread:BUF:+3.5"
    assert signed == 2.0
    assert polarity == "endorse"

    negated = iter_scored_spreads("Avoid BUF +3.5 stay away", weight=2.0)
    assert len(negated) == 1
    assert negated[0][2] == -2.0
    assert negated[0][3] == "negate"

    assert iter_scored_spreads("Opening number BUF +3.5", weight=2.0) == []

    # Short title that is just the spread counts as an implicit endorse
    title_only = iter_scored_spreads("BUF +3.5", weight=1.5)
    assert len(title_only) == 1
    assert title_only[0][3] == "endorse"


def test_sentiment_consensus_threshold_and_net_score():
    posts = [
        SimpleNamespace(
            title="Taking PHI -7 lock",
            selftext="",
            score=10,
            num_comments=2,
            comments=[],
        ),
        SimpleNamespace(
            title="Also leaning PHI -7",
            selftext="",
            score=5,
            num_comments=0,
            comments=[],
        ),
        SimpleNamespace(
            title="Fade DAL -3 trap",
            selftext="",
            score=20,
            num_comments=4,
            comments=[],
        ),
    ]
    rows = build_sentiment_spread_consensus(posts)
    by_key = {r.key: r for r in rows}
    assert "spread:PHI:-7" in by_key
    phi = by_key["spread:PHI:-7"]
    assert phi.endorse_hits == 2
    assert phi.weighted_score > 0

    dal = by_key["spread:DAL:-3"]
    assert dal.endorse_hits == 0
    assert dal.negate_hits == 1
    assert dal.weighted_score < 0

    qualified = filter_sentiment_rows(rows, min_endorsements=2, min_weighted_score=3.0)
    assert [r.key for r in qualified] == ["spread:PHI:-7"]
