"""Repos criados nos ultimos N dias com alta velocidade de estrelas."""
from __future__ import annotations

import re
import time
from datetime import datetime, timedelta, timezone

import httpx

from src.config import HTTP_HEADERS, env, load_yaml
from src.models import Item

API = "https://api.github.com/search/repositories"

# Listas genericas / fora do nicho / spam de estrelas
SPAM_RE = re.compile(
    r"awesome-|uncensored|trading|crypto|airdrop|free-chatgpt|prompt-list", re.IGNORECASE
)


def is_spam(repo: dict) -> bool:
    return bool(SPAM_RE.search(f"{repo.get('name', '')} {repo.get('description') or ''}"))


def collect() -> list[Item]:
    cfg = load_yaml("sources.yaml")["github"]
    since = (datetime.now(timezone.utc) - timedelta(days=cfg["created_within_days"])).strftime("%Y-%m-%d")
    headers = {**HTTP_HEADERS, "Accept": "application/vnd.github+json"}
    token = env("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    pause = 0.5 if token else 6.5  # busca sem token: ~10 req/min

    items: dict[str, Item] = {}
    with httpx.Client(headers=headers, timeout=20) as client:
        for i, query in enumerate(cfg["queries"]):
            if i:
                time.sleep(pause)
            q = f"{query['q']} created:>{since} stars:>={cfg['min_stars']}"
            try:
                r = client.get(API, params={"q": q, "sort": "stars", "order": "desc", "per_page": cfg["per_query"]})
                r.raise_for_status()
            except httpx.HTTPError as e:
                print(f"[github] query '{query['name']}' falhou: {e}")
                continue
            for repo in r.json().get("items", []):
                if is_spam(repo):
                    continue
                key = str(repo["id"])
                if key in items:
                    items[key].extra["queries"].append(query["name"])
                    continue
                created = datetime.fromisoformat(repo["created_at"].replace("Z", "+00:00"))
                items[key] = Item(
                    source="github",
                    external_id=key,
                    url=repo["html_url"],
                    title=repo["full_name"],
                    text=repo.get("description") or "",
                    author=repo["owner"]["login"],
                    created_at=created,
                    metrics={"stars": repo["stargazers_count"], "forks": repo["forks_count"]},
                    extra={"language": repo.get("language"), "topics": repo.get("topics", []), "queries": [query["name"]]},
                )
    return list(items.values())
