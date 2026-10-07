from __future__ import annotations

import csv
import json
import math
from collections import defaultdict
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from reddit_consensus.config import PROCESSED_DIR
from reddit_consensus.extract import ExtractedPick, extract_picks
from reddit_consensus.scrape import RedditPost, load_posts


@dataclass
class ConsensusRow:
    key: str
    kind: str
    label: str
    mentions: int
    weighted_score: float
    post_hits: int
    comment_hits: int
    example_posts: list[str]


def _engagement_weight(post: RedditPost) -> float:
    return 1.0 + math.log1p(max(post.score, 0)) + 0.5 * math.log1p(max(post.num_comments, 0))


def build_consensus(posts: list[RedditPost]) -> list[ConsensusRow]:
    stats: dict[str, dict[str, Any]] = defaultdict(
        lambda: {
            "kind": "",
            "label": "",
            "mentions": 0,
            "weighted_score": 0.0,
            "post_hits": 0,
            "comment_hits": 0,
            "examples": [],
        }
    )

    for post in posts:
        post_weight = _engagement_weight(post)
        body_sources = [(post.full_text(), "post", post_weight, post.title[:120])]
        for comment in post.comments:
            cw = 1.0 + math.log1p(max(int(comment.get("score") or 0), 0))
            body_sources.append((comment.get("body") or "", "comment", cw, post.title[:120]))

        for text, origin, weight, example in body_sources:
            picks: list[ExtractedPick] = extract_picks(text)
            for pick in picks:
                bucket = stats[pick.key]
                bucket["kind"] = pick.kind
                bucket["label"] = pick.label
                bucket["mentions"] += 1
                bucket["weighted_score"] += weight
                if origin == "post":
                    bucket["post_hits"] += 1
                else:
                    bucket["comment_hits"] += 1
                if example and example not in bucket["examples"] and len(bucket["examples"]) < 5:
                    bucket["examples"].append(example)

    rows: list[ConsensusRow] = []
    for key, b in stats.items():
        rows.append(
            ConsensusRow(
                key=key,
                kind=b["kind"],
                label=b["label"],
                mentions=int(b["mentions"]),
                weighted_score=float(b["weighted_score"]),
                post_hits=int(b["post_hits"]),
                comment_hits=int(b["comment_hits"]),
                example_posts=list(b["examples"]),
            )
        )

    rows.sort(key=lambda r: (r.mentions, r.weighted_score), reverse=True)
    return rows


def save_consensus(rows: list[ConsensusRow], *, days: int, meta: dict[str, Any]) -> tuple[Path, Path]:
    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    json_path = PROCESSED_DIR / f"consensus_{days}d.json"
    csv_path = PROCESSED_DIR / f"consensus_{days}d.csv"

    payload = {
        "meta": meta,
        "consensus": [asdict(r) for r in rows],
    }
    json_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    with csv_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "label",
                "kind",
                "mentions",
                "weighted_score",
                "post_hits",
                "comment_hits",
                "key",
            ],
        )
        writer.writeheader()
        for r in rows:
            writer.writerow(
                {
                    "label": r.label,
                    "kind": r.kind,
                    "mentions": r.mentions,
                    "weighted_score": round(r.weighted_score, 3),
                    "post_hits": r.post_hits,
                    "comment_hits": r.comment_hits,
                    "key": r.key,
                }
            )

    return json_path, csv_path


def analyze_file(input_path: Path, *, days: int) -> tuple[list[ConsensusRow], dict[str, Any]]:
    posts, meta = load_posts(input_path)
    rows = build_consensus(posts)
    meta = {**meta, "consensus_rows": len(rows)}
    return rows, meta
