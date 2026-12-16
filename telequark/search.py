"""Concurrent Telegram public channel search with relevance ranking and live Quark verification."""

from __future__ import annotations

import concurrent.futures
import html
import logging
import re
import urllib.parse
from dataclasses import dataclass
from typing import Any

import requests

from .quark_client import QuarkClient

logger = logging.getLogger("telequark.search")

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)


@dataclass
class SearchResult:
    pwd_id: str
    share_url: str
    title: str
    date: str
    channel: str
    relevance: int = 0
    item_count: int = 0
    preview: str = ""


def strip_html(raw: str) -> str:
    raw = re.sub(r"<br\s*/?>", "\n", raw)
    raw = re.sub(r"<[^>]+>", "", raw)
    return html.unescape(raw)


def clean_post_title(text: str, fallback: str) -> str:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    for line in lines[:5]:
        if "http" in line or "pan.quark.cn" in line:
            continue
        cleaned = re.sub(r"^(名称|资源名称|片名|剧名|标题|影视名称)\s*[:：]\s*", "", line)
        cleaned = re.sub(r"^[🎬📺🔥⭐️✨🎉📌👉\s]+", "", cleaned).strip()
        if len(cleaned) >= 2:
            return cleaned[:65]
    return fallback


def compute_relevance(keyword: str, title: str, plain_text: str) -> int:
    """Score how closely a Telegram post matches the user's query."""
    kw = keyword.strip().lower()
    if not kw:
        return 1
    t_low = title.lower()
    p_low = plain_text.lower()

    if kw in t_low:
        return 3
    if kw in p_low:
        return 2

    tokens = [tok for tok in re.split(r"[\s\-_·:：]+", kw) if tok]
    if len(tokens) > 1 and all(tok in p_low for tok in tokens):
        return 2

    # Normalized compact match (ignores spaces/punctuation)
    compact_kw = re.sub(r"[\s\-_·:：第季部]+", "", kw)
    compact_title = re.sub(r"[\s\-_·:：第季部]+", "", t_low)
    if len(compact_kw) >= 2 and compact_kw in compact_title:
        return 2

    if len(compact_kw) >= 2:
        matched_chars = sum(1 for ch in set(compact_kw) if ch in compact_title)
        if matched_chars / len(set(compact_kw)) >= 0.75:
            return 1
    return 0


def parse_channel_html(
    html_text: str, ch_name: str, keyword: str
) -> list[SearchResult]:
    """Extract Quark share results from a Telegram web channel search page."""
    results: list[SearchResult] = []
    blocks = html_text.split("tgme_widget_message_wrap")
    for blk in blocks[1:]:
        if "pan.quark.cn/s/" not in blk:
            continue
        m_url = re.search(r"https?://pan\.quark\.cn/s/([A-Za-z0-9]+)", blk)
        if not m_url:
            continue
        pwd_id = m_url.group(1)
        share_url = f"https://pan.quark.cn/s/{pwd_id}"

        m_text = re.search(
            r'class="tgme_widget_message_text[^"]*"[^>]*>(.*?)</div>', blk, re.S
        )
        plain = strip_html(m_text.group(1)) if m_text else ""

        m_pwd = re.search(r"(?:提取码|密码|口令)\s*[:：]?\s*([A-Za-z0-9]{4})\b", plain)
        if m_pwd:
            share_url += f"?pwd={m_pwd.group(1)}"

        m_date = re.search(r'datetime="([0-9]{4}-[0-9]{2}-[0-9]{2})', blk)
        post_date = m_date.group(1) if m_date else "0000-00-00"

        title = clean_post_title(plain, keyword)
        rel = compute_relevance(keyword, title, plain)
        if rel <= 0:
            continue

        results.append(
            SearchResult(
                pwd_id=pwd_id,
                share_url=share_url,
                title=title,
                date=post_date,
                channel=ch_name,
                relevance=rel,
            )
        )
    return results


def search_single_channel(
    channel: dict[str, Any],
    keyword: str,
    *,
    channel_base: str = "https://telegram.me/s",
    proxies: dict[str, str] | None = None,
    timeout: int = 10,
) -> list[SearchResult]:
    ch_id = str(channel.get("id", "")).strip()
    ch_name = str(channel.get("name", ch_id))
    if not ch_id:
        return []
    url = f"{channel_base.rstrip('/')}/{ch_id}?q={urllib.parse.quote(keyword)}"
    try:
        resp = requests.get(
            url, headers={"User-Agent": USER_AGENT}, proxies=proxies, timeout=timeout
        )
        if resp.status_code != 200:
            return []
        return parse_channel_html(resp.text, ch_name, keyword)
    except Exception as exc:
        logger.debug("Channel %s search failed: %s", ch_id, exc)
        return []


def search_quark_links(
    keyword: str,
    channels: list[dict[str, Any]],
    *,
    quark_client: QuarkClient | None = None,
    channel_base: str = "https://telegram.me/s",
    proxies: dict[str, str] | None = None,
    max_results: int = 6,
) -> list[SearchResult]:
    """Search channels concurrently, rank by relevance & recency, and verify links live."""
    raw: list[SearchResult] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as ex:
        futs = [
            ex.submit(
                search_single_channel,
                ch,
                keyword,
                channel_base=channel_base,
                proxies=proxies,
            )
            for ch in channels
        ]
        for fut in concurrent.futures.as_completed(futs):
            raw.extend(fut.result())

    # Deduplicate by pwd_id keeping highest relevance / newest post
    dedup: dict[str, SearchResult] = {}
    for item in raw:
        prev = dedup.get(item.pwd_id)
        if not prev or (item.relevance, item.date) > (prev.relevance, prev.date):
            dedup[item.pwd_id] = item

    candidates = sorted(
        dedup.values(), key=lambda x: (x.relevance, x.date), reverse=True
    )[:12]
    if not candidates:
        return []

    if quark_client is None or not quark_client.cookie:
        return candidates[:max_results]

    def _check(cand: SearchResult) -> SearchResult | None:
        try:
            info = quark_client.inspect_share(cand.share_url)
            if not info:
                return None
            cand.item_count = len(info.items)
            cand.preview = info.preview_name[:35]
            return cand
        except Exception:
            return None

    verified: list[SearchResult] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as ex:
        futs = [ex.submit(_check, c) for c in candidates]
        for fut in concurrent.futures.as_completed(futs):
            res = fut.result()
            if res is not None:
                verified.append(res)

    verified.sort(key=lambda x: (x.relevance, x.date), reverse=True)
    return verified[:max_results]
