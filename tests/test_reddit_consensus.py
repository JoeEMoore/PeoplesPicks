from reddit_consensus.consensus import build_consensus
from reddit_consensus.extract import extract_picks
from reddit_consensus.nfl_filter import filter_nfl_posts, is_nfl_post
from reddit_consensus.scrape import RedditPost


def test_extract_spread_and_total():
    text = "Hammering Chiefs -3.5 and Over 47.5 in KC vs BUF"
    picks = extract_picks(text)
    keys = {p.key for p in picks}
    assert "spread:KC:-3.5" in keys
    assert "total:over:47.5" in keys


def test_consensus_counts_mentions():
    posts = [
        RedditPost(
            id="1",
            title="Week 4",
            selftext="Taking KC -3.5 and BUF ML",
            author="a",
            created_utc=1,
            score=10,
            num_comments=2,
            url="",
            permalink="",
            source="test",
        ),
        RedditPost(
            id="2",
            title="Picks",
            selftext="Also on KC -3.5",
            author="b",
            created_utc=2,
            score=5,
            num_comments=0,
            url="",
            permalink="",
            source="test",
        ),
    ]
    rows = build_consensus(posts)
    spread = next(r for r in rows if r.key == "spread:KC:-3.5")
    assert spread.mentions >= 2


def test_nfl_filter_keeps_nfl_drops_other_sports():
    assert is_nfl_post("NFL Week 4 locks", "Taking Chiefs -3.5")
    assert is_nfl_post("KC -3.5", "Chiefs cover easy")
    assert not is_nfl_post("NBA parlays", "Lakers ML and Celtics -4")
    assert not is_nfl_post("MLB card", "Yankees -1.5 run line")
    assert not is_nfl_post("NCAAF College Football Betting and Picks - 9/9/25", "")

    posts = [
        RedditPost(
            id="1",
            title="NFL Sunday",
            selftext="BUF +3 lean",
            author="a",
            created_utc=1,
            score=1,
            num_comments=0,
            url="",
            permalink="",
            source="test",
        ),
        RedditPost(
            id="2",
            title="UFC fights tonight",
            selftext="Moneyline on the favorite",
            author="b",
            created_utc=2,
            score=1,
            num_comments=0,
            url="",
            permalink="",
            source="test",
        ),
    ]
    kept = filter_nfl_posts(posts)
    assert [p.id for p in kept] == ["1"]
