"""Configuration and persistent JSON state management for TeleQuark."""

from __future__ import annotations

import json
import os
import re
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

# Intentionally empty: TeleQuark ships with NO built-in resource channels or piracy sites.
# Users configure their own search sources (PanSou, custom search API, channels, or direct links).
DEFAULT_CHANNELS: list[dict[str, Any]] = []

DEFAULT_EXCLUDE_KEYWORDS = ["纯享", "花絮", "预告", "先导", "推广", "加群", "公众号", "二维码"]
DEFAULT_EXCLUDE_EXTENSIONS = [".jpg", ".jpeg", ".png", ".gif", ".webp", ".txt", ".url", ".html", ".htm"]


def _parse_bool(val: str | None, default: bool) -> bool:
    if val is None or val == "":
        return default
    return val.strip().lower() in {"1", "true", "yes", "on"}


def _parse_csv(val: str | None, default: list[str]) -> list[str]:
    if val is None:
        return list(default)
    return [x.strip() for x in re.split(r"[,，|]", val) if x.strip()]


def _parse_str_set(val: str | None) -> set[str]:
    if not val:
        return set()
    return {x.strip() for x in re.split(r"[,，\s]+", val.strip()) if x.strip()}


@dataclass
class Settings:
    # Core & storage
    quark_cookie: str
    data_dir: Path
    save_base_dir: str
    cron_schedule: str
    tz: str
    exclude_keywords: list[str]
    exclude_extensions: list[str]
    max_search_results: int
    notify_on_no_update: bool

    # Built-in Web UI (domestic direct, zero proxy)
    web_enabled: bool
    web_host: str
    web_port: int
    web_password: str

    # Search providers (all BYO / optional)
    pansou_url: str
    custom_search_url: str
    tg_channel_base: str
    proxy_url: str
    force_ipv4: bool

    # Optional Telegram Bot
    tg_bot_token: str
    tg_chat_ids: set[int]
    tg_api_base: str

    # Optional Feishu Bot (WebSocket long connection, no public IP needed)
    feishu_app_id: str
    feishu_app_secret: str
    feishu_allowed_users: set[str]
    feishu_webhook_url: str

    # Optional DingTalk Bot (Stream long connection, no public IP needed)
    dingtalk_client_id: str
    dingtalk_client_secret: str
    dingtalk_allowed_users: set[str]
    dingtalk_webhook_url: str

    # Optional Bark push
    bark_url: str

    @classmethod
    def from_env(cls) -> "Settings":
        raw_ids = os.environ.get("TG_CHAT_ID", "")
        chat_ids: set[int] = set()
        for part in re.split(r"[,，\s]+", raw_ids.strip()):
            if part:
                chat_ids.add(int(part))

        save_dir = os.environ.get("SAVE_BASE_DIR", "/夸克转存").strip() or "/夸克转存"
        if not save_dir.startswith("/"):
            save_dir = "/" + save_dir
        save_dir = re.sub(r"/{2,}", "/", save_dir).rstrip("/") or "/夸克转存"

        proxy = (
            os.environ.get("PROXY_URL")
            or os.environ.get("HTTPS_PROXY")
            or os.environ.get("HTTP_PROXY")
            or ""
        ).strip()

        ext_raw = os.environ.get("EXCLUDE_EXTENSIONS")
        if ext_raw is None:
            exclude_exts = list(DEFAULT_EXCLUDE_EXTENSIONS)
        else:
            exclude_exts = [
                (x if x.startswith(".") else f".{x}").lower()
                for x in _parse_csv(ext_raw, [])
            ]

        return cls(
            quark_cookie=os.environ.get("QUARK_COOKIE", "").strip(),
            data_dir=Path(os.environ.get("DATA_DIR", "/app/data")),
            save_base_dir=save_dir,
            cron_schedule=os.environ.get("CRON_SCHEDULE", "0 8,18,20 * * *").strip(),
            tz=os.environ.get("TZ", "Asia/Shanghai").strip(),
            exclude_keywords=_parse_csv(os.environ.get("EXCLUDE_KEYWORDS"), DEFAULT_EXCLUDE_KEYWORDS),
            exclude_extensions=exclude_exts,
            max_search_results=max(1, min(10, int(os.environ.get("MAX_SEARCH_RESULTS", "6")))),
            notify_on_no_update=_parse_bool(os.environ.get("NOTIFY_ON_NO_UPDATE"), False),
            web_enabled=_parse_bool(os.environ.get("WEB_ENABLED"), True),
            web_host=os.environ.get("WEB_HOST", "0.0.0.0").strip() or "0.0.0.0",
            web_port=int(os.environ.get("WEB_PORT", "5080")),
            web_password=os.environ.get("WEB_PASSWORD", "").strip(),
            pansou_url=os.environ.get("PANSOU_URL", "").strip().rstrip("/"),
            custom_search_url=os.environ.get("CUSTOM_SEARCH_URL", "").strip(),
            tg_channel_base=os.environ.get("TG_CHANNEL_BASE", "https://telegram.me/s").strip().rstrip("/"),
            proxy_url=proxy,
            force_ipv4=_parse_bool(os.environ.get("FORCE_IPV4"), True),
            tg_bot_token=os.environ.get("TG_BOT_TOKEN", "").strip(),
            tg_chat_ids=chat_ids,
            tg_api_base=os.environ.get("TG_API_BASE", "https://api.telegram.org").strip().rstrip("/"),
            feishu_app_id=os.environ.get("FEISHU_APP_ID", "").strip(),
            feishu_app_secret=os.environ.get("FEISHU_APP_SECRET", "").strip(),
            feishu_allowed_users=_parse_str_set(os.environ.get("FEISHU_ALLOWED_USERS")),
            feishu_webhook_url=os.environ.get("FEISHU_WEBHOOK_URL", "").strip(),
            dingtalk_client_id=os.environ.get("DINGTALK_CLIENT_ID", "").strip(),
            dingtalk_client_secret=os.environ.get("DINGTALK_CLIENT_SECRET", "").strip(),
            dingtalk_allowed_users=_parse_str_set(os.environ.get("DINGTALK_ALLOWED_USERS")),
            dingtalk_webhook_url=os.environ.get("DINGTALK_WEBHOOK_URL", "").strip(),
            bark_url=os.environ.get("BARK_URL", "").strip().rstrip("/"),
        )

    @property
    def requests_proxies(self) -> dict[str, str] | None:
        if not self.proxy_url:
            return None
        return {"http": self.proxy_url, "https": self.proxy_url}


class StateStore:
    """Thread-safe JSON persistence for cookie, tasks, search overrides, and channels."""

    def __init__(self, data_dir: Path, initial_cookie: str = "") -> None:
        self.data_dir = data_dir
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.state_file = self.data_dir / "state.json"
        self.channels_file = self.data_dir / "channels.json"
        self._lock = threading.RLock()
        self._init_files(initial_cookie)

    def _init_files(self, initial_cookie: str) -> None:
        with self._lock:
            if not self.state_file.exists():
                self._write_json(
                    self.state_file,
                    {
                        "cookie": initial_cookie,
                        "tasks": [],
                        "last_sign_date": "",
                        "pansou_url": "",
                        "custom_search_url": "",
                    },
                )
            elif initial_cookie:
                data = self._read_json(self.state_file, {})
                if not data.get("cookie"):
                    data["cookie"] = initial_cookie
                    self._write_json(self.state_file, data)

            if not self.channels_file.exists():
                self._write_json(self.channels_file, list(DEFAULT_CHANNELS))

    @staticmethod
    def _read_json(path: Path, default: Any) -> Any:
        try:
            with path.open("r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return default

    @staticmethod
    def _write_json(path: Path, data: Any) -> None:
        tmp = path.with_suffix(path.suffix + ".tmp")
        with tmp.open("w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)

    def get_cookie(self, fallback: str = "") -> str:
        with self._lock:
            data = self._read_json(self.state_file, {})
            return str(data.get("cookie") or fallback or "").strip()

    def set_cookie(self, cookie: str) -> None:
        cleaned = cookie.strip()
        if cleaned.lower().startswith("cookie:"):
            cleaned = cleaned[7:].strip()
        with self._lock:
            data = self._read_json(self.state_file, {"tasks": [], "last_sign_date": ""})
            data["cookie"] = cleaned
            self._write_json(self.state_file, data)

    def get_search_urls(self, env_pansou: str = "", env_custom: str = "") -> tuple[str, str]:
        with self._lock:
            data = self._read_json(self.state_file, {})
            p = str(data.get("pansou_url") or env_pansou or "").strip().rstrip("/")
            c = str(data.get("custom_search_url") or env_custom or "").strip()
            return p, c

    def set_search_urls(self, pansou_url: str | None = None, custom_search_url: str | None = None) -> None:
        with self._lock:
            data = self._read_json(self.state_file, {"cookie": "", "tasks": [], "last_sign_date": ""})
            if pansou_url is not None:
                data["pansou_url"] = pansou_url.strip().rstrip("/")
            if custom_search_url is not None:
                data["custom_search_url"] = custom_search_url.strip()
            self._write_json(self.state_file, data)

    def get_last_sign_date(self) -> str:
        with self._lock:
            data = self._read_json(self.state_file, {})
            return str(data.get("last_sign_date") or "")

    def set_last_sign_date(self, date_str: str) -> None:
        with self._lock:
            data = self._read_json(self.state_file, {"tasks": [], "cookie": ""})
            data["last_sign_date"] = date_str
            self._write_json(self.state_file, data)

    def list_tasks(self) -> list[dict[str, Any]]:
        with self._lock:
            data = self._read_json(self.state_file, {})
            return list(data.get("tasks", []))

    def add_task(self, name: str, share_url: str, save_path: str) -> tuple[bool, str]:
        with self._lock:
            data = self._read_json(self.state_file, {"cookie": "", "tasks": [], "last_sign_date": ""})
            tasks = data.setdefault("tasks", [])
            for t in tasks:
                if t.get("share_url") == share_url:
                    return False, "该分享链接已在每日追更列表中"
            tasks.append(
                {
                    "name": name,
                    "share_url": share_url,
                    "save_path": save_path,
                    "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                    "enabled": True,
                }
            )
            self._write_json(self.state_file, data)
            return True, "已加入每日追更列表"

    def remove_task(self, index: int) -> tuple[bool, str]:
        with self._lock:
            data = self._read_json(self.state_file, {})
            tasks = data.get("tasks", [])
            if 0 <= index < len(tasks):
                removed = tasks.pop(index)
                data["tasks"] = tasks
                self._write_json(self.state_file, data)
                return True, str(removed.get("name", ""))
            return False, ""

    def list_channels(self, enabled_only: bool = False) -> list[dict[str, Any]]:
        with self._lock:
            channels = self._read_json(self.channels_file, [])
            if enabled_only:
                return [c for c in channels if c.get("enabled", True)]
            return list(channels)

    def add_channel(self, channel_id: str, name: str = "") -> tuple[bool, str]:
        cid = channel_id.strip().lstrip("@")
        cid = re.sub(r"^https?://(?:t\.me|telegram\.me)/(?:s/)?", "", cid).strip("/")
        if not re.fullmatch(r"[A-Za-z0-9_]{3,64}", cid):
            return False, "频道 ID 格式不正确（仅支持字母、数字、下划线）"
        with self._lock:
            channels = self._read_json(self.channels_file, [])
            for c in channels:
                if c.get("id", "").lower() == cid.lower():
                    c["enabled"] = True
                    if name:
                        c["name"] = name
                    self._write_json(self.channels_file, channels)
                    return True, f"已重新启用频道 {cid}"
            channels.append({"id": cid, "name": name or cid, "enabled": True})
            self._write_json(self.channels_file, channels)
            return True, f"已添加搜索频道 {name or cid} ({cid})"

    def remove_channel(self, channel_id: str) -> tuple[bool, str]:
        cid = channel_id.strip().lstrip("@").lower()
        with self._lock:
            channels = self._read_json(self.channels_file, [])
            kept = [c for c in channels if str(c.get("id", "")).lower() != cid]
            if len(kept) == len(channels):
                return False, f"未找到频道 {channel_id}"
            self._write_json(self.channels_file, kept)
            return True, f"已移除频道 {channel_id}"
