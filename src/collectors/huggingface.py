"""Hugging Face: Daily Papers + Trending Spaces."""
from __future__ import annotations

from datetime import datetime

import httpx

from src.config import HTTP_HEADERS, load_yaml
from src.models import Item


def _dt(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def collect() -> list[Item]:
    cfg = load_yaml("sources.yaml")["huggingface"]
    items: list[Item] = []
    with httpx.Client(headers=HTTP_HEADERS, timeout=20) as client:
        try:
            r = client.get("https://huggingface.co/api/daily_papers", params={"limit": cfg["daily_papers_limit"]})
            r.raise_for_status()
            for entry in r.json():
                paper = entry.get("paper", {})
                upvotes = paper.get("upvotes", 0)
                if upvotes < cfg["min_paper_upvotes"]:
                    continue
                pid = paper.get("id")
                items.append(Item(
                    source="hf_paper",
                    external_id=pid,
                    url=f"https://huggingface.co/papers/{pid}",
                    title=paper.get("title", ""),
                    text=(paper.get("summary") or "").replace("\n", " "),
                    author=(paper.get("organization") or {}).get("fullname", ""),
                    created_at=_dt(paper.get("publishedAt") or entry.get("publishedAt")),
                    metrics={"upvotes": upvotes, "comments": entry.get("numComments", 0)},
                ))
        except httpx.HTTPError as e:
            print(f"[huggingface] daily papers falhou: {e}")

        try:
            r = client.get("https://huggingface.co/api/spaces", params={
                "sort": "trendingScore", "direction": -1, "limit": cfg["trending_spaces_limit"]})
            r.raise_for_status()
            for sp in r.json():
                sid = sp.get("id")
                items.append(Item(
                    source="hf_space",
                    external_id=sid,
                    url=f"https://huggingface.co/spaces/{sid}",
                    title=sid,
                    text=sp.get("cardData", {}).get("short_description", "") if isinstance(sp.get("cardData"), dict) else "",
                    author=sp.get("author", ""),
                    created_at=_dt(sp.get("createdAt")),
                    metrics={"likes": sp.get("likes", 0), "trending": sp.get("trendingScore", 0)},
                ))
        except httpx.HTTPError as e:
            print(f"[huggingface] trending spaces falhou: {e}")
    return items
