"""Coleta de tweets via twscrape (cookies auth_token + ct0 de conta secundaria)."""
from __future__ import annotations

import asyncio
import random
from datetime import datetime, timedelta, timezone

from src.config import DATA_DIR, env, load_yaml
from src.models import Item
from src.storage.db import Storage

ACCOUNTS_DB = DATA_DIR / "twscrape_accounts.db"

AUTH_WARNING = (
    "⚠️ Sniper X: cookies da conta secundária expiraram ou foram bloqueados. "
    "Atualize X_AUTH_TOKEN e X_CT0 nos Secrets."
)
_AUTH_MARKERS = (
    "401", "403", "unauthorized", "forbidden", "could not authenticate", "authenticate",
    "bad guest token", "account suspended", "locked", "no account", "noaccount",
    "not logged in", "login required", "ct0",
)


class XAuthError(RuntimeError):
    """Cookies expirados/bloqueados ou nenhuma conta ativa no pool do twscrape."""


def _delay_range() -> tuple[float, float]:
    def _f(name: str, default: float) -> float:
        try:
            return max(0.0, float(env(name, str(default))))
        except ValueError:
            return default
    lo, hi = _f("X_DELAY_MIN", 1.5), _f("X_DELAY_MAX", 3.5)
    return (lo, hi) if lo <= hi else (hi, lo)


def _looks_like_auth_error(e: Exception) -> bool:
    msg = f"{type(e).__name__} {e}".lower()
    return any(m in msg for m in _AUTH_MARKERS)


async def _has_active_account(api) -> bool:
    try:
        return any(getattr(a, "active", False) for a in await api.pool.get_all())
    except Exception:  # noqa: BLE001 - na duvida, deixa seguir
        return True


def _notify_auth_failure() -> None:
    try:
        from src.delivery.telegram import send_message
        send_message(AUTH_WARNING)
    except Exception as e:  # noqa: BLE001
        print(f"[x] nao consegui avisar no Telegram: {type(e).__name__}: {e}")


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
    delay_min, delay_max = _delay_range()
    if not await _has_active_account(api):
        print("[x] nenhuma conta ativa no pool do twscrape")
        _notify_auth_failure()
        raise XAuthError("nenhuma conta ativa no pool")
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
                    if _looks_like_auth_error(e) or not await _has_active_account(api):
                        _notify_auth_failure()
                        raise XAuthError(str(e)) from e
                await asyncio.sleep(random.uniform(delay_min, delay_max))  # rate-limit seguro
    finally:
        if own_storage:
            storage.close()
    return items
