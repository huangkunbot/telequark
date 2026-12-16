"""Notification helpers (Bark + Telegram)."""

from __future__ import annotations

import logging
import urllib.parse

import requests

logger = logging.getLogger("telequark.notify")


class Notifier:
    def __init__(
        self,
        *,
        bark_url: str = "",
        tg_bot_token: str = "",
        tg_chat_ids: set[int] | None = None,
        tg_api_base: str = "https://api.telegram.org",
        proxies: dict[str, str] | None = None,
    ) -> None:
        self.bark_url = bark_url.rstrip("/")
        self.tg_bot_token = tg_bot_token
        self.tg_chat_ids = tg_chat_ids or set()
        self.tg_api_base = tg_api_base.rstrip("/")
        self.proxies = proxies

    def send_bark(self, title: str, body: str, group: str = "TeleQuark") -> bool:
        if not self.bark_url:
            return False
        try:
            url = (
                f"{self.bark_url}/"
                f"{urllib.parse.quote(title, safe='')}/"
                f"{urllib.parse.quote(body, safe='')}"
            )
            resp = requests.get(url, params={"group": group}, timeout=10)
            return resp.status_code == 200
        except Exception as exc:
            logger.warning("Bark notification failed: %s", exc)
            return False

    def send_telegram(self, text: str) -> bool:
        if not self.tg_bot_token or not self.tg_chat_ids:
            return False
        ok_all = True
        for cid in self.tg_chat_ids:
            try:
                resp = requests.post(
                    f"{self.tg_api_base}/bot{self.tg_bot_token}/sendMessage",
                    json={
                        "chat_id": cid,
                        "text": text,
                        "parse_mode": "HTML",
                        "disable_web_page_preview": True,
                    },
                    proxies=self.proxies,
                    timeout=15,
                )
                if resp.status_code != 200:
                    ok_all = False
            except Exception as exc:
                logger.warning("Telegram notification to %s failed: %s", cid, exc)
                ok_all = False
        return ok_all

    def send_all(self, title: str, body: str, tg_html: str | None = None) -> None:
        self.send_bark(title, body)
        self.send_telegram(tg_html or f"<b>{title}</b>\n{body}")
