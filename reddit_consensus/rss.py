from __future__ import annotations

import re
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any

from reddit_consensus.config import SUBREDDIT, USER_AGENT
from reddit_consensus.scrape import RedditPost, _cutoff_ts

ATOM = "{http://www.w3.org/2005/Atom}"


def _parse_entry(entry: ET.Element) -> RedditPost | None:
    title_el = entry.find(f"{ATOM}title")
    link_el = entry.find(f"{ATOM}link")
    updated_el = entry.find(f"{ATOM}updated")
    author_el = entry.find(f"{ATOM}author")
    content_el = entry.find(f"{ATOM}content")
    id_el = entry.find(f"{ATOM}id")

    title = (title_el.text or "") if title_el is not None else ""
    link = link_el.get("href") if link_el is not None else ""
    post_id = ""
    if id_el is not None and id_el.text:
        raw_id = id_el.text.strip()
        if raw_id.startswith("t3_"):
            post_id = raw_id.replace("t3_", "", 1)
        else:
            m = re.search(r"/comments/([a-z0-9]+)/", raw_id)
            if m:
                post_id = m.group(1)
    if not post_id and link:
        m = re.search(r"/comments/([a-z0-9]+)/", link)
        if m:
            post_id = m.group(1)
    if not post_id:
        return None

    created = 0.0
    if updated_el is not None and updated_el.text:
        try:
            created = parsedate_to_datetime(updated_el.text).timestamp()
        except (TypeError, ValueError):
            try:
                created = datetime.fromisoformat(updated_el.text.replace("Z", "+00:00")).timestamp()
            except ValueError:
                created = 0.0

    author = ""
    if author_el is not None:
        name_el = author_el.find(f"{ATOM}name")
        if name_el is not None and name_el.text:
            author = name_el.text.replace("/u/", "")

    selftext = ""
    if content_el is not None and content_el.text:
        selftext = re.sub(r"<[^>]+>", " ", content_el.text)
        selftext = re.sub(r"\s+", " ", selftext).strip()

    return RedditPost(
        id=post_id,
        title=title,
        selftext=selftext,
        author=author,
        created_utc=created,
        score=0,
        num_comments=0,
        url=link,
        permalink=link,
        source="scrapling_rss",
    )


def _fetch_rss_body(url: str) -> str:
    """Fetch RSS with Scrapling, then httpx with backoff on 429."""
    import httpx
    from scrapling.fetchers import Fetcher

    resp = Fetcher.get(url, headers={"User-Agent": USER_AGENT}, timeout=45)
    if getattr(resp, "status", 0) == 200:
        body = getattr(resp, "text", None) or ""
        if body.strip():
            return body

    delay = 2.0
    with httpx.Client(timeout=45.0, headers={"User-Agent": USER_AGENT}) as client:
        for _ in range(6):
            r = client.get(url)
            if r.status_code == 200 and r.text.strip():
                return r.text
            if r.status_code == 429:
                time.sleep(delay)
                delay = min(delay * 1.8, 45.0)
                continue
            break
    return ""


def fetch_rss_scrapling(
    *,
    days: int = 14,
    limit: int = 100,
    max_pages: int = 40,
    subreddit: str = SUBREDDIT,
) -> list[RedditPost]:
    """Fetch posts via Reddit Atom RSS (Scrapling first, httpx fallback)."""
    cutoff = _cutoff_ts(days)
    posts: list[RedditPost] = []
    seen: set[str] = set()
    after: str | None = None

    for _ in range(max_pages):
        url = f"https://www.reddit.com/r/{subreddit}/new.rss?limit={limit}"
        if after:
            url += f"&after={after}"
        body = _fetch_rss_body(url)
        if not body.strip():
            break
        root = ET.fromstring(body)
        entries = root.findall(f"{ATOM}entry")
        if not entries:
            break
        oldest = None
        page_added = 0
        for entry in entries:
            post = _parse_entry(entry)
            if not post or post.id in seen:
                continue
            seen.add(post.id)
            oldest = post.created_utc if oldest is None else min(oldest, post.created_utc)
            if post.created_utc < cutoff:
                continue
            posts.append(post)
            page_added += 1
        last = _parse_entry(entries[-1])
        after = f"t3_{last.id}" if last else None
        if oldest is not None and oldest < cutoff:
            break
        if page_added == 0 and after is None:
            break
        time.sleep(1.2)

    posts.sort(key=lambda p: p.created_utc, reverse=True)
    return posts
