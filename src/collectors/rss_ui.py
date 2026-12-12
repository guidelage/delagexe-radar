"""Feeds RSS de UI/UX e design engineering (Codrops, Product Hunt)."""
from __future__ import annotations

import re
from calendar import timegm
from datetime import datetime, timedelta, timezone

import feedparser
import httpx

from src.config import HTTP_HEADERS, load_yaml
from src.models import Item

_TAG = re.compile(r"<[^>]+>")


def collect() -> list[Item]:
    cfg = load_yaml("sources.yaml")["rss"]
    cutoff = datetime.now(timezone.utc) - timedelta(days=cfg["max_age_days"])
    items: list[Item] = []
    with httpx.Client(headers=HTTP_HEADERS, timeout=20, follow_redirects=True) as client:
        for feed in cfg["feeds"]:
            try:
                r = client.get(feed["url"])
                r.raise_for_status()
            except httpx.HTTPError as e:
                print(f"[rss] {feed['name']} falhou: {e}")
                continue
            parsed = feedparser.parse(r.content)
            for entry in parsed.entries:
                ts = entry.get("published_parsed") or entry.get("updated_parsed")
                created = datetime.fromtimestamp(timegm(ts), tz=timezone.utc) if ts else None
                if created and created < cutoff:
                    continue
                link = entry.get("link", "")
                items.append(Item(
                    source="rss",
                    external_id=entry.get("id") or link,
                    url=link,
                    title=entry.get("title", ""),
                    text=_TAG.sub(" ", entry.get("summary", "")).strip()[:600],
                    author=feed["name"],
                    created_at=created,
                    extra={"feed": feed["name"]},
                ))
    return items
