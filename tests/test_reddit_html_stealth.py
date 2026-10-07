from reddit_consensus.html_stealth import _element_to_post, _parse_created


class _FakeEl:
    def __init__(self, attrib, text=""):
        self.attrib = attrib
        self.text = text


def test_parse_created_timestamp():
    ts = _parse_created("2026-10-05T15:49:49.780000+0000")
    assert ts > 1_700_000_000


def test_element_to_post_reads_score():
    el = _FakeEl(
        {
            "author": "tester",
            "score": "7",
            "comment-count": "4",
            "post-title": "KC -3.5 lock",
            "permalink": "/r/NFLBETS/comments/abc123/kc_35_lock/",
            "created-timestamp": "2026-10-05T15:49:49.780000+0000",
        }
    )
    post = _element_to_post(el)
    assert post is not None
    assert post.id == "abc123"
    assert post.score == 7
    assert post.num_comments == 4
    assert post.source == "scrapling_html_stealthy"
