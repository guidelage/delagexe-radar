"""Coleta de tweets via twscrape (cookies auth_token + ct0 de conta secundaria)."""
from __future__ import annotations

import asyncio
import random
from datetime import datetime, timedelta, timezone

from src.config import DATA_DIR, env, load_yaml
from src.models import Item
from src.storage.db import Storage

ACCOUNTS_DB = DATA_DIR / "twscrape_accounts.db"


async def _build_api():
    from twscrape import API

    auth_token, ct0, username = env("X_AUTH_TOKEN"), env("X_CT0"), env("X_BURNER_USERNAME")
    if not (auth_token and ct0 and username):
        raise RuntimeError("Defina X_AUTH_TOKEN, X_CT0 e X_BURNER_USERNAME no .env")

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    api = API(str(ACCOUNTS_DB))
    # Mantem a conta entre execucoes: recriar zera os locks de rate limit do twscrape.
    # So recria se os cookies do .env mudaram.
    try:
        acc = await api.pool.get(username)
        same = (acc.cookies or {}).get("auth_token") == auth_token and (acc.cookies or {}).get("ct0") == ct0
    except Exception:  # noqa: BLE001 - conta inexistente
        same = False
    if not same:
        await api.pool.delete_accounts(username)
        await api.pool.add_account(
            username, "unused-password", "unused@example.com", "unused-password",
            cookies=f"auth_token={auth_token}; ct0={ct0}",
        )
    return api


def _media_url(media) -> str | None:
    """Primeira foto ou thumbnail de video/gif que o proprio twscrape ja devolve (sem requisicao extra)."""
    if not media:
        return None
    for photo in getattr(media, "photos", None) or []:
        if getattr(photo, "url", None):
            return photo.url
    for kind in ("videos", "animated"):
        for v in getattr(media, kind, None) or []:
            if getattr(v, "thumbnailUrl", None):
                return v.thumbnailUrl
    return None


def _to_item(t, tier: int) -> Item:
    media = getattr(t, "media", None)
    has_video = bool(media and (getattr(media, "videos", None) or getattr(media, "animated", None)))
    has_photo = bool(media and getattr(media, "photos", None))
    user = t.user
    display = (getattr(user, "displayname", None) or "").strip()
    who = f"{display} (@{user.username})" if display else f"@{user.username}"
    text = getattr(t, "rawContent", None) or getattr(t, "renderedContent", "") or ""

    # Contexto extra para o curador: quote tweet e URLs expandidas
    quoted = getattr(t, "quotedTweet", None)
    if quoted is not None:
        qtext = getattr(quoted, "rawContent", None) or ""
        qname = (getattr(quoted.user, "displayname", None) or "").strip()
        qwho = f"{qname} (@{quoted.user.username})" if qname else f"@{quoted.user.username}"
        text += f"\n\n[Cita {qwho}]: {qtext}"
        for l in getattr(quoted, "links", None) or []:
            text += f"\n[link do tweet citado]: {l.url}"
    links = [l.url for l in (getattr(t, "links", None) or []) if getattr(l, "url", None)]
    if links:
        text += "\n\n[links]: " + " ".join(links)
    card = getattr(t, "card", None)
    if card is not None and getattr(card, "title", None):
        text += f"\n[card]: {card.title} - {getattr(card, 'description', '') or ''}"

    return Item(
        source="x",
        external_id=str(t.id),
        url=t.url,
        title=who,
        text=text,
        author=who,
        created_at=t.date,
        metrics={
            "likes": t.likeCount, "retweets": t.retweetCount, "replies": t.replyCount,
            "quotes": t.quoteCount, "views": getattr(t, "viewCount", None) or 0,
            "followers": user.followersCount, "has_video": has_video, "has_photo": has_photo,
        },
        extra={"tier": tier, "handle": user.username, "display_name": display, "media_url": _media_url(media)},
    )


async def collect(
    tiers: list[int] | None = None,
    lookback_minutes: int = 120,
    per_user: int = 10,
    storage: Storage | None = None,
) -> list[Item]:
    tiers = tiers or [1]
    watch = load_yaml("watchlist.yaml")["tiers"]
    api = await _build_api()
    own_storage = storage is None
    storage = storage or Storage()
    cutoff = datetime.now(timezone.utc) - timedelta(minutes=lookback_minutes)
    items: list[Item] = []

    try:
        for tier in tiers:
            for handle in watch[tier]["handles"]:
                try:
                    uid = storage.kv_get(f"x_uid:{handle.lower()}")
                    if not uid:
                        user = await api.user_by_login(handle)
                        if not user:
                            print(f"[x] @{handle}: usuario nao encontrado")
                            continue
                        uid = str(user.id)
                        storage.kv_set(f"x_uid:{handle.lower()}", uid)
                    count = 0
                    async for t in api.user_tweets(int(uid), limit=per_user):
                        if t.retweetedTweet or t.inReplyToTweetId:
                            continue
                        if t.date < cutoff:
                            continue
                        items.append(_to_item(t, tier))
                        count += 1
                    print(f"[x] @{handle}: {count} tweets na janela")
                except Exception as e:  # noqa: BLE001 - uma conta falhar nao derruba o ciclo
                    print(f"[x] @{handle} falhou: {type(e).__name__}: {e}")
                await asyncio.sleep(random.uniform(1.5, 3.5))  # rate-limit seguro
    finally:
        if own_storage:
            storage.close()
    return items
