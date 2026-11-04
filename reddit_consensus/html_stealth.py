from __future__ import annotations

import logging
import re
import time
from datetime import datetime
from typing import Any
from urllib.parse import urljoin

from reddit_consensus.config import DEFAULT_DAYS, SUBREDDIT
from reddit_consensus.scrape import RedditPost, _cutoff_ts

logger = logging.getLogger(__name__)


def listing_html_url(subreddit: str) -> str:
    return f"https://www.reddit.com/r/{subreddit}/new/"


def _parse_created(value: Any) -> float:
    if value is None:
        return 0.0
    raw = str(value).strip()
    if not raw:
        return 0.0
    try:
        num = float(raw)
        if num > 1e12:
            num /= 1000.0
        if num > 1e9:
            return num
    except ValueError:
        pass
    raw = raw.replace("+0000", "+00:00").replace("Z", "+00:00")
    try:
        return datetime.fromisoformat(raw).timestamp()
    except ValueError:
        return 0.0


def _post_id_from_permalink(permalink: str) -> str:
    m = re.search(r"/comments/([a-z0-9]+)/", permalink or "")
    return m.group(1) if m else ""


def _element_to_post(el: Any) -> RedditPost | None:
    attrs = getattr(el, "attrib", None) or {}
    get = attrs.get if hasattr(attrs, "get") else lambda k, d=None: attrs[k] if k in attrs else d

    permalink = str(get("permalink") or "")
    post_id = _post_id_from_permalink(permalink) or str(get("id") or "").replace("t3_", "")
    title = str(get("post-title") or get("title") or "").strip()
    if not post_id or not title:
        return None

    try:
        score = int(float(get("score") or 0))
    except (TypeError, ValueError):
        score = 0
    try:
        n_comments = int(float(get("comment-count") or 0))
    except (TypeError, ValueError):
        n_comments = 0

    selftext = ""
    try:
        text = (el.text or "").strip()
        if text and text != title:
            selftext = text[:4000]
    except Exception:  # noqa: BLE001
        selftext = ""

    url = urljoin("https://www.reddit.com", permalink) if permalink else ""
    return RedditPost(
        id=post_id,
        title=title,
        selftext=selftext,
        author=str(get("author") or ""),
        created_utc=_parse_created(get("created-timestamp")),
        score=score,
        num_comments=n_comments,
        url=url,
        permalink=permalink,
        source="scrapling_html_stealthy",
    )


def _harvest(page) -> list[RedditPost]:
    found: list[RedditPost] = []
    for el in page.css("shreddit-post"):
        post = _element_to_post(el)
        if post:
            found.append(post)
    return found


def _session_kwargs() -> dict[str, Any]:
    return {
        "headless": True,
        # Reddit keeps websockets open; network_idle often hangs forever.
        "network_idle": False,
        # Cloudflare solver waits a long time when there is no challenge.
        "solve_cloudflare": False,
        "hide_canvas": True,
        "block_webrtc": True,
        "disable_resources": True,
        "timeout": 45000,
        "wait": 800,
        "wait_selector": "shreddit-post",
        "wait_selector_state": "attached",
    }


def fetch_html_stealthy(
    *,
    days: int = DEFAULT_DAYS,
    max_scrolls: int = 0,
    max_pages: int = 20,
    subreddit: str = SUBREDDIT,
) -> list[RedditPost]:
    """
    Primary Reddit scrape path per Scrapling docs / issue #402:

    One StealthySession reused across `?after=` pages (avoids relaunch hangs).
    """
    if max_scrolls:
        logger.info(
            "Ignoring --scrolls=%s (HTML scroll corrupts /new/ feed); using after= pagination",
            max_scrolls,
        )

    from scrapling.fetchers import StealthySession

    cutoff = _cutoff_ts(days)
    by_id: dict[str, RedditPost] = {}
    listing_url = listing_html_url(subreddit)

    logger.info("Stealthy HTML scrape: r/%s/new (single browser session)", subreddit)

    try:
        with StealthySession(**_session_kwargs()) as session:
            def fetch_page(url: str, page_label: str) -> list[RedditPost]:
                t0 = time.time()
                logger.info("Fetching %s ...", page_label)
                page = session.fetch(url)
                status = getattr(page, "status", None)
                batch = _harvest(page)
                logger.info(
                    "%s done: status=%s posts=%s (+%.1fs)",
                    page_label,
                    status,
                    len(batch),
                    time.time() - t0,
                )
                return batch

            try:
                batch = fetch_page(listing_url, "page 0")
            except Exception as exc:  # noqa: BLE001
                logger.error("StealthySession page 0 failed: %s", exc)
                return []

            for post in batch:
                by_id[post.id] = post

            for p in sorted(batch, key=lambda x: x.created_utc, reverse=True)[:3]:
                logger.info(
                    "sample id=%s score=%s comments=%s created=%s title=%r",
                    p.id,
                    p.score,
                    p.num_comments,
                    p.created_utc,
                    p.title[:60],
                )

            def dated_posts() -> list[RedditPost]:
                return [p for p in by_id.values() if p.created_utc > 0]

            def oldest_post() -> RedditPost | None:
                d = dated_posts()
                return min(d, key=lambda p: p.created_utc) if d else None

            oldest = oldest_post()
            logger.info(
                "After page 0: %s unique posts (oldest=%s cutoff=%s)",
                len(by_id),
                oldest.created_utc if oldest else None,
                cutoff,
            )

            after = f"t3_{oldest.id}" if oldest else None
            for page_i in range(1, max_pages + 1):
                if not after or not oldest or oldest.created_utc <= cutoff:
                    break
                url = f"{listing_url}?count={25 * page_i}&after={after}"
                try:
                    batch = fetch_page(url, f"page {page_i} after={after}")
                except Exception as exc:  # noqa: BLE001
                    logger.warning(
                        "Page %s failed (%s); returning %s posts collected so far",
                        page_i,
                        exc,
                        len(by_id),
                    )
                    break

                new = 0
                for post in batch:
                    if post.id not in by_id:
                        by_id[post.id] = post
                        new += 1
                logger.info("Page %s: +%s new (total unique=%s)", page_i, new, len(by_id))
                if new == 0:
                    logger.info("No new posts on page %s; stopping", page_i)
                    break

                oldest = oldest_post()
                after = f"t3_{oldest.id}" if oldest else None
                time.sleep(0.8)
    except Exception as exc:  # noqa: BLE001
        logger.error("StealthySession failed: %s", exc)
        if not by_id:
            return []

    in_window = [p for p in by_id.values() if p.created_utc >= cutoff]
    if in_window:
        posts = in_window
    elif by_id:
        newest = max((p.created_utc for p in by_id.values() if p.created_utc > 0), default=0)
        if newest and (time.time() - newest) < 3 * 86400:
            logger.warning("Keeping %s HTML posts despite cutoff mismatch", len(by_id))
            posts = list(by_id.values())
        else:
            logger.warning(
                "Dropping %s HTML posts — timestamps look stale (newest=%s)",
                len(by_id),
                newest,
            )
            posts = []
    else:
        posts = []

    posts.sort(key=lambda p: p.created_utc or 0, reverse=True)
    logger.info("Stealthy HTML scrape collected %s posts within %sd", len(posts), days)
    return posts
