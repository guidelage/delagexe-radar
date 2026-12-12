"""Deduplicacao por (source, external_id) e URL no SQLite."""
from __future__ import annotations

from src.models import Item
from src.storage.db import Storage


def filter_new(items: list[Item], storage: Storage) -> list[Item]:
    seen_in_batch: set[str] = set()
    fresh: list[Item] = []
    for it in items:
        if it.url in seen_in_batch:
            continue
        if storage.item_seen(it.source, it.external_id, it.url):
            continue
        seen_in_batch.add(it.url)
        fresh.append(it)
    return fresh


def unique_urls(items: list[Item]) -> list[Item]:
    """Sem consultar o banco: so remove URLs repetidas dentro do lote (--ignore-seen)."""
    seen: set[str] = set()
    out: list[Item] = []
    for it in items:
        if it.url not in seen:
            seen.add(it.url)
            out.append(it)
    return out
