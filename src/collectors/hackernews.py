"""Hacker News (Algolia API): front page + Show HN filtrados por keywords."""
from __future__ import annotations

import re
import time
from datetime import datetime, timezone

import httpx

from src.config import HTTP_HEADERS, load_yaml
from src.models import Item

ALGOLIA = "https://hn.algolia.com/api/v1/search_by_date"


def _matcher(keywords: list[str]) -> re.Pattern:
    parts = [r"(?<![\w-])" + re.escape(k) + r"(?![\w-])" for k in keywords]
    return re.compile("|".join(parts), re.IGNORECASE)


def collect() -> list[Item]:
    cfg = load_yaml("sources.yaml")["hackernews"]
    since = int(time.time() - cfg["lookback_hours"] * 3600)
    matcher = _matcher(cfg["keywords"])
    items: dict[str, Item] = {}

    runs = [("front_page", cfg["front_page_min_points"]), ("show_hn", cfg["show_hn_min_points"])]
    with httpx.Client(headers=HTTP_HEADERS, timeout=20) as client:
        for tag, min_points in runs:
            try:
                r = client.get(ALGOLIA, params={
                    "tags": tag,
                    "numericFilters": f"created_at_i>{since},points>={min_points}",
                    "hitsPerPage": cfg["hits_per_page"],
                })
                r.raise_for_status()
            except httpx.HTTPError as e:
                print(f"[hackernews] {tag} falhou: {e}")
                continue
            for hit in r.json().get("hits", []):
                title = hit.get("title") or ""
                if not matcher.search(title):
                    continue
                oid = hit["objectID"]
                if oid in items:
                    continue
                items[oid] = Item(
                    source="hn",
                    external_id=oid,
                    url=hit.get("url") or f"https://news.ycombinator.com/item?id={oid}",
                    title=title,
                    author=hit.get("author", ""),
                    created_at=datetime.fromtimestamp(hit["created_at_i"], tz=timezone.utc),
                    metrics={"points": hit.get("points", 0), "comments": hit.get("num_comments", 0)},
                    extra={"hn_url": f"https://news.ycombinator.com/item?id={oid}", "show_hn": tag == "show_hn"},
                )
    return list(items.values())
