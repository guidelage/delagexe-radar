"""Busca a midia real (gif/print/og:image) de um item. Chamado so para os itens escolhidos pelo curador."""
from __future__ import annotations

import re
from urllib.parse import urljoin, urlparse

import httpx

from src.config import HTTP_HEADERS, env
from src.models import Item

TIMEOUT = 5.0
_IMG_EXT = (".gif", ".png", ".jpg", ".jpeg", ".webp")
_SKIP = ("shields.io", "badge", "star-history", "avatar", "favicon", ".svg", "githubusercontent.com/u/",
         "travis-ci", "codecov", "sponsor", "buymeacoffee", "ko-fi", "api.star-history", "visitor-badge")

_MD_IMG = re.compile(r"!\[[^\]]*\]\(\s*<?([^)\s>]+)>?(?:\s+[\"'][^)]*[\"'])?\s*\)")
_HTML_IMG = re.compile(r"<img\b[^>]*?\bsrc\s*=\s*[\"']([^\"']+)[\"']", re.IGNORECASE)
_HTML_SRCSET_SOURCE = re.compile(r"<source\b[^>]*?\bsrcset\s*=\s*[\"']([^\"'\s,]+)", re.IGNORECASE)
_META = re.compile(r"<meta\b[^>]*>", re.IGNORECASE)
_ATTR = re.compile(r"([\w:-]+)\s*=\s*[\"']([^\"']*)[\"']")


def _is_good_image(url: str) -> bool:
    low = url.lower()
    if any(s in low for s in _SKIP):
        return False
    path = urlparse(low).path
    # github.com/user-attachments/assets/<uuid> nao tem extensao, mas e print/gif real do README
    return path.endswith(_IMG_EXT) or "github.com/user-attachments/assets/" in low


def _absolutize(url: str, full_name: str) -> str:
    """Resolve caminho relativo do README para raw.githubusercontent.com."""
    url = url.strip()
    if url.startswith("//"):
        return "https:" + url
    if url.startswith(("http://", "https://")):
        m = re.match(r"https?://github\.com/([^/]+)/([^/]+)/(?:blob|raw)/(.+)", url)
        if m:  # link de pagina do github -> arquivo cru
            return f"https://raw.githubusercontent.com/{m.group(1)}/{m.group(2)}/{m.group(3).split('?')[0]}"
        return url
    path = url.removeprefix("./").lstrip("/")
    return f"https://raw.githubusercontent.com/{full_name}/HEAD/{path}"


def extract_readme_image(readme: str, full_name: str) -> str | None:
    """Primeiro gif/print real do README (ignora badges, icones e svg)."""
    candidates: list[tuple[int, str]] = []
    for rx in (_MD_IMG, _HTML_IMG, _HTML_SRCSET_SOURCE):
        for m in rx.finditer(readme):
            candidates.append((m.start(), m.group(1)))
    for _, raw in sorted(candidates):
        url = _absolutize(raw, full_name)
        if _is_good_image(url):
            return url
    return None


def extract_og_image(html: str, page_url: str) -> str | None:
    """og:image ou twitter:image (resolve URL relativa)."""
    found: dict[str, str] = {}
    for tag in _META.findall(html[:300_000]):
        attrs = {k.lower(): v for k, v in _ATTR.findall(tag)}
        key = (attrs.get("property") or attrs.get("name") or "").lower()
        content = attrs.get("content")
        if content and key in ("og:image", "og:image:url", "twitter:image", "twitter:image:src"):
            found.setdefault(key, content)
    for key in ("og:image", "og:image:url", "twitter:image", "twitter:image:src"):
        if key in found:
            return urljoin(page_url, found[key].replace("&amp;", "&"))
    return None


def _fetch_og(client: httpx.Client, url: str) -> str | None:
    try:
        r = client.get(url)
        r.raise_for_status()
        return extract_og_image(r.text, str(r.url))
    except httpx.HTTPError:
        return None


def _github_media(client: httpx.Client, item: Item) -> str | None:
    full = item.title  # "owner/repo"
    headers = {}
    if token := env("GITHUB_TOKEN"):
        headers["Authorization"] = f"Bearer {token}"
    for name in ("README.md", "readme.md", "Readme.md"):
        try:
            r = client.get(f"https://raw.githubusercontent.com/{full}/HEAD/{name}", headers=headers)
        except httpx.HTTPError:
            continue
        if r.status_code == 200:
            img = extract_readme_image(r.text, full)
            if img:
                return img
            break
    return _fetch_og(client, item.url)  # fallback: card og:image do repo


def find_media(item: Item) -> str | None:
    """Retorna a URL da midia ou None. Nunca levanta excecao."""
    try:
        if item.source == "x":
            return item.extra.get("media_url")  # ja capturada pelo twscrape, sem requisicao extra
        with httpx.Client(headers=HTTP_HEADERS, timeout=TIMEOUT, follow_redirects=True) as client:
            if item.source == "github":
                return _github_media(client, item)
            if item.source in ("hf_paper", "hf_space", "hn", "rss"):
                return _fetch_og(client, item.url)
    except Exception as e:  # noqa: BLE001
        print(f"[media] falhou para {item.url}: {type(e).__name__}: {e}")
    return None
