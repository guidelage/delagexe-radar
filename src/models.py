from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any


@dataclass
class Item:
    """Item coletado de qualquer fonte (tweet, repo, paper, post do HN, RSS)."""

    source: str  # x | github | hf_paper | hf_space | hn | rss
    external_id: str
    url: str
    title: str
    text: str = ""
    author: str = ""
    created_at: datetime | None = None
    metrics: dict[str, Any] = field(default_factory=dict)
    extra: dict[str, Any] = field(default_factory=dict)
    score: float = 0.0

    @property
    def age_hours(self) -> float:
        if not self.created_at:
            return 24.0
        dt = self.created_at
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        delta = datetime.now(timezone.utc) - dt
        return max(delta.total_seconds() / 3600, 1 / 60)
