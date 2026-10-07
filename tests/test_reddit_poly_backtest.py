from nflbets.backtest.reddit_poly import (
    _poly_pnl,
    actionable_from_consensus_row,
    top_actionable_pick,
)
from reddit_consensus.consensus import ConsensusRow


def test_actionable_spread_maps_to_team():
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
    pick = actionable_from_consensus_row(row)
    assert pick is not None
    assert pick.team == "CLE"


def test_top_actionable_skips_totals():
    rows = [
        ConsensusRow("total:over:28.5", "total", "Over 28.5", 3, 9.0, 3, 0, []),
        ConsensusRow("ml:PIT", "ml", "PIT ML", 2, 4.0, 2, 0, []),
    ]
    pick, rank = top_actionable_pick(rows, team_filter={"PIT", "CLE"})
    assert pick is not None
    assert pick.team == "PIT"
    assert pick.kind == "ml"


def test_prefers_spread_over_mention():
    rows = [
        ConsensusRow("mention:CLE", "team_mention", "CLE (mentioned)", 5, 10.0, 5, 0, []),
        ConsensusRow("spread:PIT:-3", "spread", "PIT -3", 1, 2.0, 1, 0, []),
    ]
    pick, _ = top_actionable_pick(rows, team_filter={"PIT", "CLE"})
    assert pick is not None
    assert pick.team == "PIT"
    assert pick.kind == "spread"


def test_poly_pnl_math():
    # $10 at 0.50 → 20 shares; win pays $20 → +$10
    assert abs(_poly_pnl(won=True, entry=0.5, stake=10.0) - 10.0) < 1e-9
    assert abs(_poly_pnl(won=False, entry=0.5, stake=10.0) - (-10.0)) < 1e-9
