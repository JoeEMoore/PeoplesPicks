from reddit_consensus.consensus import build_consensus
from reddit_consensus.extract import extract_picks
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
