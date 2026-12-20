"""BYO search providers (PanSou API, Custom JSON API, and user-configured Telegram channels)."""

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

_NUM_TO_CN = {
    "1": "一",
    "2": "二",
    "3": "三",
    "4": "四",
    "5": "五",
    "6": "六",
    "7": "七",
    "8": "八",
    "9": "九",
    "10": "十",
    "11": "十一",
    "12": "十二",
}
_CN_TO_NUM = {v: k for k, v in _NUM_TO_CN.items()}


@dataclass
class SearchResult:
    pwd_id: str
    share_url: str
    title: str
    date: str
    channel: str
    relevance: int = 0
    item_count: int = 0
    video_count: int = 0
    preview: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "pwd_id": self.pwd_id,
            "share_url": self.share_url,
            "title": self.title,
            "date": self.date,
            "channel": self.channel,
            "relevance": self.relevance,
            "item_count": self.item_count,
            "video_count": self.video_count,
            "preview": self.preview,
        }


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


def parse_query(keyword: str) -> tuple[str, str | None]:
    """Split a query into (base_title, optional_season_number)."""
    kw = keyword.strip()
    if not kw:
        return "", None

    m = re.search(
        r"(?:\s+|(?<=[\u4e00-\u9fff]))(?:第\s*(1[0-2]|[1-9]|十[一二]?|[一二三四五六七八九])\s*[季部]|[sS]0?([1-9]|1[0-2])|(1[0-2]|[1-9]))\s*$",
        kw,
    )
    if not m:
        return kw, None

    raw_season = m.group(1) or m.group(2) or m.group(3)
    base = kw[: m.start()].strip(" -_·:：")
    if len(base) < 2:
        return kw, None
    season_num = _CN_TO_NUM.get(raw_season, raw_season)
    return base, season_num


def season_matches_text(season_num: str, text: str) -> bool:
    cn = _NUM_TO_CN.get(season_num, "")
    patterns = [
        rf"第\s*{re.escape(season_num)}\s*[季部]",
        rf"\b[sS]0?{re.escape(season_num)}\b",
        rf"(?<![0-9A-Za-z]){re.escape(season_num)}(?![0-9KkPp])",
    ]
    if cn:
        patterns.append(rf"第\s*{re.escape(cn)}\s*[季部]")
    return any(re.search(pat, text) for pat in patterns)


def compute_relevance(keyword: str, title: str, plain_text: str) -> int:
    """Score how closely a post matches the user's query (0 = unrelated noise)."""
    kw = keyword.strip().lower()
    if not kw:
        return 1

    base, season_num = parse_query(keyword)
    base_low = base.lower()
    t_low = title.lower()
    p_low = plain_text.lower()

    base_score = 0
    if kw in t_low:
        base_score = 4
    elif base_low in t_low:
        base_score = 3
    elif kw in p_low or base_low in p_low:
        base_score = 2
    else:
        tokens = [tok for tok in re.split(r"[\s\-_·:：]+", base_low) if tok]
        if len(tokens) > 1 and all(tok in p_low for tok in tokens):
            base_score = 2
        else:
            compact_base = re.sub(r"[\s\-_·:：]+", "", base_low)
            compact_title = re.sub(r"[\s\-_·:：]+", "", t_low)
            if len(compact_base) >= 2 and compact_base in compact_title:
                base_score = 3

    if base_score == 0:
        return 0

    if season_num:
        if season_matches_text(season_num, title):
            base_score += 2
        elif season_matches_text(season_num, plain_text):
            base_score += 1

    return base_score


def parse_channel_html(
    html_text: str, ch_name: str, keyword: str
) -> list[SearchResult]:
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
    query_override: str | None = None,
    channel_base: str = "https://telegram.me/s",
    proxies: dict[str, str] | None = None,
    timeout: int = 10,
) -> list[SearchResult]:
    ch_id = str(channel.get("id", "")).strip()
    ch_name = str(channel.get("name", ch_id))
    if not ch_id:
        return []
    q = query_override or keyword
    url = f"{channel_base.rstrip('/')}/{ch_id}?q={urllib.parse.quote(q)}"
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


def _parse_generic_json_items(payload: Any, keyword: str, default_source: str) -> list[SearchResult]:
    """Extract Quark links from PanSou or custom JSON search API responses."""
    results: list[SearchResult] = []
    items: list[dict[str, Any]] = []

    if isinstance(payload, list):
        items = [x for x in payload if isinstance(x, dict)]
    elif isinstance(payload, dict):
        data = payload.get("data", payload)
        if isinstance(data, list):
            items = [x for x in data if isinstance(x, dict)]
        elif isinstance(data, dict):
            merged = data.get("merged_by_type", {})
            if isinstance(merged, dict) and isinstance(merged.get("quark"), list):
                items.extend(x for x in merged["quark"] if isinstance(x, dict))
            for key in ("results", "items", "list"):
                if isinstance(data.get(key), list):
                    items.extend(x for x in data[key] if isinstance(x, dict))

    for entry in items:
        raw_url = str(entry.get("url") or entry.get("link") or entry.get("share_url") or "")
        m_url = re.search(r"https?://pan\.quark\.cn/s/([A-Za-z0-9]+)", raw_url)
        if not m_url:
            continue
        pwd_id = m_url.group(1)
        share_url = f"https://pan.quark.cn/s/{pwd_id}"
        pwd = str(entry.get("password") or entry.get("pwd") or "").strip()
        if pwd and "pwd=" not in share_url:
            share_url += f"?pwd={pwd}"
        title = str(
            entry.get("note") or entry.get("title") or entry.get("name") or keyword
        ).strip()[:65]
        raw_dt = str(entry.get("datetime") or entry.get("date") or entry.get("time") or "")
        m_date = re.search(r"([0-9]{4}-[0-9]{2}-[0-9]{2})", raw_dt)
        post_date = m_date.group(1) if m_date else "0000-00-00"
        rel = compute_relevance(keyword, title, title)
        if rel <= 0:
            continue
        results.append(
            SearchResult(
                pwd_id=pwd_id,
                share_url=share_url,
                title=title,
                date=post_date,
                channel=str(entry.get("source") or entry.get("channel") or default_source),
                relevance=rel,
            )
        )
    return results


def search_pansou(pansou_url: str, keyword: str, *, timeout: int = 12) -> list[SearchResult]:
    if not pansou_url:
        return []
    base, _ = parse_query(keyword)
    q = base or keyword
    try:
        resp = requests.get(
            f"{pansou_url.rstrip('/')}/api/search",
            params={"kw": q, "cloud_types": "quark", "res": "merge"},
            headers={"User-Agent": USER_AGENT},
            timeout=timeout,
        )
        if resp.status_code != 200:
            return []
        return _parse_generic_json_items(resp.json(), keyword, "PanSou")
    except Exception as exc:
        logger.warning("PanSou search failed: %s", exc)
        return []


def search_custom_api(custom_url: str, keyword: str, *, timeout: int = 12) -> list[SearchResult]:
    """Query a user-supplied custom JSON search endpoint (supports {keyword} placeholder)."""
    if not custom_url:
        return []
    base, _ = parse_query(keyword)
    q = base or keyword
    encoded = urllib.parse.quote(q)
    if "{keyword}" in custom_url:
        url = custom_url.replace("{keyword}", encoded)
        params = None
    else:
        url = custom_url
        params = {"q": q, "keyword": q}
    try:
        resp = requests.get(
            url, params=params, headers={"User-Agent": USER_AGENT}, timeout=timeout
        )
        if resp.status_code != 200:
            return []
        return _parse_generic_json_items(resp.json(), keyword, "自定义源")
    except Exception as exc:
        logger.warning("Custom search API failed: %s", exc)
        return []


def search_quark_links(
    keyword: str,
    channels: list[dict[str, Any]],
    *,
    quark_client: QuarkClient | None = None,
    channel_base: str = "https://telegram.me/s",
    pansou_url: str = "",
    custom_search_url: str = "",
    proxies: dict[str, str] | None = None,
    max_results: int = 6,
) -> list[SearchResult]:
    """Search user-configured providers concurrently, rank by relevance & recency, and verify live."""
    base, season_num = parse_query(keyword)
    tg_query = base if (season_num and base) else keyword

    raw: list[SearchResult] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
        futs = [
            ex.submit(
                search_single_channel,
                ch,
                keyword,
                query_override=tg_query,
                channel_base=channel_base,
                proxies=proxies,
            )
            for ch in channels
        ]
        if pansou_url:
            futs.append(ex.submit(search_pansou, pansou_url, keyword))
        if custom_search_url:
            futs.append(ex.submit(search_custom_api, custom_search_url, keyword))
        for fut in concurrent.futures.as_completed(futs):
            raw.extend(fut.result())

    dedup: dict[str, SearchResult] = {}
    for item in raw:
        prev = dedup.get(item.pwd_id)
        if not prev or (item.relevance, item.date) > (prev.relevance, prev.date):
            dedup[item.pwd_id] = item

    candidates = sorted(
        dedup.values(), key=lambda x: (x.relevance, x.date), reverse=True
    )[:14]
    if not candidates:
        return []

    if quark_client is None or not quark_client.cookie:
        return candidates[:max_results]

    def _check(cand: SearchResult) -> SearchResult | None:
        try:
            inspector = getattr(quark_client, "inspect_share_deep", quark_client.inspect_share)
            info = inspector(cand.share_url)
            if not info:
                return None
            cand.item_count = len(info.items)
            cand.video_count = getattr(info, "video_count", 0) or len(info.items)
            cand.preview = (getattr(info, "sample_file", "") or info.preview_name)[:42]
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

    verified.sort(
        key=lambda x: (
            x.relevance,
            1 if x.video_count >= 2 else 0,
            x.video_count,
            x.date,
        ),
        reverse=True,
    )
    return verified[:max_results]
