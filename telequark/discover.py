"""Public Douban trending catalog discovery (metadata only) and allowlisted poster proxy."""

from __future__ import annotations

import logging
import threading
import time
import urllib.parse
from typing import Any

import requests

logger = logging.getLogger("telequark.discover")

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)

CATEGORIES: dict[str, dict[str, str]] = {
    "variety": {"label": "热门综艺", "type": "tv", "tag": "综艺"},
    "cn_tv": {"label": "国产剧", "type": "tv", "tag": "国产剧"},
    "tv_hot": {"label": "热门剧集", "type": "tv", "tag": "热门"},
    "movie_hot": {"label": "热门电影", "type": "movie", "tag": "热门"},
    "movie_new": {"label": "最新电影", "type": "movie", "tag": "最新"},
    "anime": {"label": "热门动漫", "type": "tv", "tag": "日本动画"},
}

CACHE_TTL_SECONDS = 900  # 15 minutes
_CACHE: dict[str, tuple[float, list[dict[str, Any]]]] = {}
_CACHE_LOCK = threading.Lock()


def resolve_category_from_text(arg: str) -> str:
    """Resolve a user-supplied Chinese or English category hint to a CATEGORIES key."""
    low = arg.strip().lower()
    if not low:
        return "variety"
    if low in CATEGORIES:
        return low
    if "国产" in low:
        return "cn_tv"
    if "剧" in low or "tv" in low:
        return "tv_hot"
    if "新" in low and "电影" in low:
        return "movie_new"
    if "电影" in low or "movie" in low:
        return "movie_hot"
    if "动" in low or "番" in low or "anime" in low:
        return "anime"
    return "variety"


def is_allowed_poster_url(url: str) -> bool:
    """Strictly allowlist HTTPS Douban CDN image hosts to prevent SSRF."""
    try:
        parsed = urllib.parse.urlparse(url)
        if parsed.scheme != "https":
            return False
        host = (parsed.hostname or "").lower()
        return host == "doubanio.com" or host.endswith(".doubanio.com")
    except Exception:
        return False


def fetch_trending(
    category: str = "variety",
    *,
    limit: int = 24,
    sort: str = "recommend",
    timeout: int = 10,
) -> list[dict[str, Any]]:
    """Fetch trending Douban titles (cached 15 min)."""
    cat_key = category if category in CATEGORIES else "variety"
    cat = CATEGORIES[cat_key]
    sort_key = sort if sort in {"recommend", "time", "rank"} else "recommend"
    limit = max(1, min(40, int(limit)))
    cache_key = f"{cat_key}:{sort_key}:{limit}"

    now = time.time()
    with _CACHE_LOCK:
        cached = _CACHE.get(cache_key)
        if cached and (now - cached[0] < CACHE_TTL_SECONDS):
            return list(cached[1])

    try:
        resp = requests.get(
            "https://movie.douban.com/j/search_subjects",
            params={
                "type": cat["type"],
                "tag": cat["tag"],
                "sort": sort_key,
                "page_limit": str(limit),
                "page_start": "0",
            },
            headers={
                "User-Agent": USER_AGENT,
                "Referer": "https://movie.douban.com/",
                "Accept": "application/json, text/plain, */*",
            },
            timeout=timeout,
        )
        if resp.status_code != 200:
            logger.warning("Douban trending HTTP %s for %s", resp.status_code, cat_key)
            return []
        raw_items = resp.json().get("subjects", [])
        items: list[dict[str, Any]] = []
        for s in raw_items:
            cover = str(s.get("cover") or "")
            items.append(
                {
                    "id": str(s.get("id") or ""),
                    "title": str(s.get("title") or "").strip(),
                    "rate": str(s.get("rate") or "").strip(),
                    "cover": cover,
                    "url": str(s.get("url") or ""),
                    "is_new": bool(s.get("is_new", False)),
                }
            )
        with _CACHE_LOCK:
            _CACHE[cache_key] = (now, items)
        return list(items)
    except Exception as exc:
        logger.warning("Failed fetching Douban trending (%s): %s", cat_key, exc)
        return []


def fetch_poster_bytes(url: str, timeout: int = 10) -> tuple[bytes, str] | None:
    """Download an allowlisted Douban poster image with required Referer header."""
    if not is_allowed_poster_url(url):
        return None
    try:
        resp = requests.get(
            url,
            headers={
                "User-Agent": USER_AGENT,
                "Referer": "https://movie.douban.com/",
            },
            timeout=timeout,
        )
        if resp.status_code != 200:
            return None
        ctype = resp.headers.get("Content-Type", "image/jpeg")
        if not ctype.startswith("image/"):
            return None
        return resp.content, ctype
    except Exception:
        return None
