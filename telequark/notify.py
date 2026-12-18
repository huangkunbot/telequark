"""Multi-channel notification helpers (Bark, Feishu Webhook, DingTalk Webhook, Telegram)."""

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
        feishu_webhook_url: str = "",
        dingtalk_webhook_url: str = "",
        tg_bot_token: str = "",
        tg_chat_ids: set[int] | None = None,
        tg_api_base: str = "https://api.telegram.org",
        proxies: dict[str, str] | None = None,
    ) -> None:
        self.bark_url = bark_url.rstrip("/")
        self.feishu_webhook_url = feishu_webhook_url.strip()
        self.dingtalk_webhook_url = dingtalk_webhook_url.strip()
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
            if len(url) > 1500:
                resp = requests.post(
                    self.bark_url,
                    json={"title": title, "body": body, "group": group},
                    timeout=10,
                )
            else:
                resp = requests.get(url, params={"group": group}, timeout=10)
            return resp.status_code == 200
        except Exception as exc:
            logger.warning("Bark notification failed: %s", exc)
            return False

    def send_feishu_webhook(self, title: str, body: str) -> bool:
        if not self.feishu_webhook_url:
            return False
        try:
            resp = requests.post(
                self.feishu_webhook_url,
                json={"msg_type": "text", "content": {"text": f"【{title}】\n{body}"}},
                timeout=10,
            )
            return resp.status_code == 200
        except Exception as exc:
            logger.warning("Feishu webhook notification failed: %s", exc)
            return False

    def send_dingtalk_webhook(self, title: str, body: str) -> bool:
        if not self.dingtalk_webhook_url:
            return False
        try:
            resp = requests.post(
                self.dingtalk_webhook_url,
                json={"msgtype": "text", "text": {"content": f"【{title}】\n{body}"}},
                timeout=10,
            )
            return resp.status_code == 200
        except Exception as exc:
            logger.warning("DingTalk webhook notification failed: %s", exc)
            return False

    def send_telegram(self, text: str, reply_markup: dict[str, Any] | None = None) -> bool:
        if not self.tg_bot_token or not self.tg_chat_ids:
            return False
        ok_all = True
        for cid in self.tg_chat_ids:
            try:
                payload: dict[str, Any] = {
                    "chat_id": cid,
                    "text": text,
                    "parse_mode": "HTML",
                    "disable_web_page_preview": True,
                }
                if reply_markup:
                    payload["reply_markup"] = reply_markup
                resp = requests.post(
                    f"{self.tg_api_base}/bot{self.tg_bot_token}/sendMessage",
                    json=payload,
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
        self.send_feishu_webhook(title, body)
        self.send_dingtalk_webhook(title, body)
        self.send_telegram(tg_html or f"<b>{title}</b>\n{body}")
