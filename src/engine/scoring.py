"""Velocity Score, Ratio Hunter e Media Score (0-100)."""
from __future__ import annotations

import math

from src.models import Item


def _sat(raw: float, k: float) -> float:
    """Saturacao suave: 0 -> 0, k -> ~63, 3k -> ~95."""
    return 100 * (1 - math.exp(-max(raw, 0) / k))


def _score_x(item: Item) -> float:
    m = item.metrics
    minutes = max(item.age_hours * 60, 1)
    engagement = m["likes"] + 2 * m["retweets"] + 1.5 * m["quotes"] + 0.5 * m["replies"]
    velocity = _sat(engagement / minutes, k=4)  # ~4 interacoes/min = muito forte
    # Ratio Hunter: curtidas relativas ao tamanho da audiencia (post acima da media do autor)
    ratio = _sat(m["likes"] / max(m["followers"], 1000) * 100, k=1.5)
    media = 100 if m["has_video"] else 60 if m["has_photo"] else 0
    item.extra["score_breakdown"] = {"velocity": round(velocity), "ratio": round(ratio), "media": media}
    return 0.55 * velocity + 0.30 * ratio + 0.15 * media


def _score_github(item: Item) -> float:
    per_day = item.metrics["stars"] / max(item.age_hours / 24, 0.5)
    return _sat(per_day, k=150)


def _score_hf_paper(item: Item) -> float:
    return _sat(item.metrics["upvotes"] / max(item.age_hours / 24, 0.5), k=60)


def _score_hf_space(item: Item) -> float:
    return 0.6 * _sat(item.metrics.get("trending", 0), k=50) + 0.4 * _sat(item.metrics.get("likes", 0), k=200)


def _score_hn(item: Item) -> float:
    per_hour = item.metrics["points"] / max(item.age_hours, 0.5)
    base = _sat(per_hour, k=40)
    return min(100, base + (8 if item.extra.get("show_hn") else 0))


def _score_rss(item: Item) -> float:
    # Sem metricas de engajamento: so recencia, com teto baixo (RSS nunca vence sinal real)
    return max(0.0, 40 * (1 - item.age_hours / 72))


_SCORERS = {
    "x": _score_x,
    "github": _score_github,
    "hf_paper": _score_hf_paper,
    "hf_space": _score_hf_space,
    "hn": _score_hn,
    "rss": _score_rss,
}


def score_item(item: Item) -> float:
    item.score = round(_SCORERS[item.source](item), 1)
    return item.score


def _cap_github_owners(items: list[Item], per_owner: int = 1) -> list[Item]:
    """Mantem no maximo `per_owner` repos por dono (items ja ordenados por score)."""
    counts: dict[str, int] = {}
    out: list[Item] = []
    for it in items:
        if it.source == "github":
            owner = it.author.lower()
            if counts.get(owner, 0) >= per_owner:
                continue
            counts[owner] = counts.get(owner, 0) + 1
        out.append(it)
    return out


def score_all(items: list[Item]) -> list[Item]:
    for it in items:
        score_item(it)
    ranked = sorted(items, key=lambda i: i.score, reverse=True)
    return _cap_github_owners(ranked)


_GROUPS = {"hf_paper": "huggingface", "hf_space": "huggingface"}


def diversify(ranked: list[Item], max_total: int = 15) -> list[Item]:
    """Pool misto: round-robin entre grupos de fonte (github, hn, hf, rss, x),
    pegando sempre o melhor restante de cada grupo, sem deixar um dominar."""
    buckets: dict[str, list[Item]] = {}
    for it in ranked:  # ranked ja vem ordenado por score
        buckets.setdefault(_GROUPS.get(it.source, it.source), []).append(it)
    pool: list[Item] = []
    while len(pool) < max_total and any(buckets.values()):
        # grupos ordenados pelo melhor score disponivel, para manter a qualidade
        for name in sorted((n for n, b in buckets.items() if b), key=lambda n: -buckets[n][0].score):
            if len(pool) >= max_total:
                break
            pool.append(buckets[name].pop(0))
    return pool
