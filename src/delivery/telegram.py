"""Entrega via Telegram Bot API (httpx direto, HTML parse mode)."""
from __future__ import annotations

import mimetypes
from html import escape
from urllib.parse import urlparse

import httpx

from src.config import HTTP_HEADERS, env
from src.engine.anti_slop import LINK_COMMENT_RE
from src.engine.curator import Curation
from src.models import Item

API = "https://api.telegram.org/bot{token}/{method}"
MAX_MEDIA_BYTES = 10 * 1024 * 1024

_ICONS = {
    "SNIPER REPLY": "🎯", "QRT": "🔁", "POST ORIGINAL": "✍️", "DEMO VISUAL": "🎬",
    "VITRINE OPEN-SOURCE": "📦", "RESUMO DE TERCEIROS": "🧾",
}
_OPTION_LABELS = ["📌 Opção 1 — Hype / Vitrine", "📌 Opção 2 — Direto / Opinião"]


def _creds() -> tuple[str, str]:
    token, chat_id = env("TELEGRAM_BOT_TOKEN"), env("TELEGRAM_CHAT_ID")
    if not token or not chat_id:
        raise RuntimeError("Defina TELEGRAM_BOT_TOKEN e TELEGRAM_CHAT_ID no .env")
    return token, chat_id


def send_message(text: str, disable_preview: bool = True) -> dict:
    token, chat_id = _creds()
    r = httpx.post(
        API.format(token=token, method="sendMessage"),
        json={"chat_id": chat_id, "text": text, "parse_mode": "HTML",
              "disable_web_page_preview": disable_preview},
        timeout=20,
    )
    if r.status_code != 200:
        # Nao inclui a URL (contem o token) na mensagem de erro
        raise RuntimeError(f"Telegram HTTP {r.status_code}: {r.text}")
    return r.json()


# --- midia ---------------------------------------------------------------------------
def _download(url: str) -> tuple[bytes, str]:
    """Baixa em memoria (limite 10 MB). Retorna (bytes, content_type)."""
    buf = bytearray()
    with httpx.stream("GET", url, headers=HTTP_HEADERS, timeout=10, follow_redirects=True) as r:
        r.raise_for_status()
        ctype = r.headers.get("content-type", "").split(";")[0].strip().lower()
        if int(r.headers.get("content-length") or 0) > MAX_MEDIA_BYTES:
            raise ValueError("midia maior que 10 MB")
        for chunk in r.iter_bytes():
            buf.extend(chunk)
            if len(buf) > MAX_MEDIA_BYTES:
                raise ValueError("midia maior que 10 MB")
    return bytes(buf), ctype


def _kind(data: bytes, ctype: str, url: str) -> tuple[str, str, str]:
    """Retorna (metodo, campo, nome_do_arquivo)."""
    ext = mimetypes.guess_extension(ctype) or ""
    if data[:6] in (b"GIF87a", b"GIF89a") or ctype == "image/gif":
        return "sendAnimation", "animation", "media.gif"
    if ctype.startswith("video/") or data[4:8] == b"ftyp" or urlparse(url).path.lower().endswith(".mp4"):
        return "sendAnimation", "animation", "media.mp4"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "sendPhoto", "photo", "media.webp"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "sendPhoto", "photo", "media.png"
    return "sendPhoto", "photo", f"media{ext if ext in ('.jpg', '.jpeg', '.png', '.webp') else '.jpg'}"


def send_media(media_url: str, title: str) -> None:
    """Sobe a midia (multipart) com legenda curta. Levanta excecao se falhar."""
    token, chat_id = _creds()
    data, ctype = _download(media_url)
    method, field, filename = _kind(data, ctype, media_url)
    r = httpx.post(
        API.format(token=token, method=method),
        data={"chat_id": chat_id, "caption": f"🖼️ Mídia — {title}"[:200]},
        files={field: (filename, data, ctype or "application/octet-stream")},
        timeout=30,
    )
    if r.status_code != 200:
        raise RuntimeError(f"Telegram {method} HTTP {r.status_code}: {r.text}")


# --- card de texto ---------------------------------------------------------------------
def _pre(text: str) -> str:
    # <pre>: 1 toque copia o bloco inteiro, preservando as quebras de linha
    return f"<pre>{escape(text, quote=False)}</pre>"


def _first_comment(item: Item, curation: Curation) -> str | None:
    """Bloco do 1o comentario: so fonte externa (nao-X) E alguma opcao menciona link no comentario/reply."""
    if item.source == "x":
        return None
    if not any(LINK_COMMENT_RE.search(a.text) for a in curation.angles[:2]):
        return None
    label = "Link do projeto" if item.source in ("github", "hf_space") else "Link"
    return f"{label}: {item.url}"


def format_alert(item: Item, curation: Curation, kind: str = "radar") -> str:
    """HTML do Telegram (so <b>, <pre>, <a>): cada rascunho copiavel em 1 toque."""
    icon = _ICONS.get(curation.jogada, "📡")
    parts = [
        f"{icon} <b>{escape(curation.jogada)}</b> · {escape(item.title)}",
        f"🖼️ Mídia: {escape(curation.midia_sugerida)}",
        f'🔗 <a href="{escape(item.url, quote=True)}">abrir original</a>',
    ]
    for i, angle in enumerate(curation.angles[:2]):
        parts.append(f"\n{_OPTION_LABELS[i]}\n{_pre(angle.text)}")
    comment = _first_comment(item, curation)
    if comment:
        parts.append(f"\n💬 1º Comentário (Link)\n{_pre(comment)}")
    return "\n".join(parts)


def send_alert(item: Item, curation: Curation, kind: str = "radar", media_url: str | None = None) -> str:
    if media_url:
        try:
            send_media(media_url, item.title)
        except Exception as e:  # noqa: BLE001 - midia nunca trava o alerta
            print(f"[telegram] aviso: midia nao enviada ({type(e).__name__}: {str(e)[:200]}); seguindo sem ela")
    text = format_alert(item, curation, kind)
    send_message(text)
    return text


def send_test() -> dict:
    return send_message("✅ delagexe-radar: teste de conexão com o Telegram OK.")
