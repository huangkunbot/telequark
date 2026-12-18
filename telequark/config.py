"""Configuration, persistent JSON state, and multi-user account management for TeleQuark."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

# Intentionally empty: TeleQuark ships with NO built-in resource channels or piracy sites.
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


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 200_000)
    return f"pbkdf2_sha256${salt}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        scheme, salt, hex_dk = stored_hash.split("$", 2)
        if scheme != "pbkdf2_sha256":
            return False
        dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 200_000)
        return hmac.compare_digest(dk.hex(), hex_dk)
    except Exception:
        return False


def _ensure_task_ids(tasks: list[dict[str, Any]]) -> bool:
    """Assign a stable short ID to any legacy task missing one."""
    changed = False
    for t in tasks:
        if not t.get("id"):
            t["id"] = secrets.token_hex(4)
            changed = True
    return changed


def _can_manage_task(task: dict[str, Any], requester: str | None, is_admin: bool) -> bool:
    if is_admin:
        return True
    owner = str(task.get("added_by") or "admin").lower()
    return bool(requester and owner == requester.strip().lower())


def _find_task_by_key(tasks: list[dict[str, Any]], key: str) -> dict[str, Any] | None:
    for t in tasks:
        pending = t.get("pending_replacement") or {}
        if t.get("id") == key or pending.get("proposal_id") == key:
            return t
    return None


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

    # Built-in Web UI (domestic direct, multi-user RBAC)
    web_enabled: bool
    web_host: str
    web_port: int
    web_admin_user: str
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

    # Optional Feishu Bot (WebSocket long connection)
    feishu_app_id: str
    feishu_app_secret: str
    feishu_allowed_users: set[str]
    feishu_webhook_url: str

    # Optional DingTalk Bot (Stream long connection)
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
            web_admin_user=os.environ.get("WEB_ADMIN_USER", "admin").strip() or "admin",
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
    """Thread-safe JSON persistence for cookie, tasks, search overrides, channels, and family accounts."""

    def __init__(
        self,
        data_dir: Path,
        initial_cookie: str = "",
        *,
        admin_user: str = "admin",
        admin_password: str = "",
    ) -> None:
        self.data_dir = data_dir
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.state_file = self.data_dir / "state.json"
        self.channels_file = self.data_dir / "channels.json"
        self._lock = threading.RLock()
        self._init_files(initial_cookie, admin_user, admin_password)

    def _init_files(self, initial_cookie: str, admin_user: str, admin_password: str) -> None:
        with self._lock:
            if not self.state_file.exists():
                data: dict[str, Any] = {
                    "cookie": initial_cookie,
                    "tasks": [],
                    "users": [],
                    "last_sign_date": "",
                    "pansou_url": "",
                    "custom_search_url": "",
                }
                self._write_json(self.state_file, data)
            else:
                data = self._read_json(self.state_file, {})
                changed = False
                if initial_cookie and not data.get("cookie"):
                    data["cookie"] = initial_cookie
                    changed = True
                if "users" not in data:
                    data["users"] = []
                    changed = True
                if _ensure_task_ids(data.setdefault("tasks", [])):
                    changed = True
                if changed:
                    self._write_json(self.state_file, data)

            if admin_password:
                self.ensure_admin_user(admin_user, admin_password)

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

    # ---------- Multi-user management ----------

    def ensure_admin_user(self, username: str, password: str) -> None:
        uname = username.strip() or "admin"
        with self._lock:
            data = self._read_json(self.state_file, {"users": [], "tasks": []})
            users = data.setdefault("users", [])
            if any(u.get("role") == "admin" for u in users):
                return
            users.append(
                {
                    "username": uname,
                    "display_name": "管理员",
                    "role": "admin",
                    "password_hash": hash_password(password),
                    "enabled": True,
                    "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                }
            )
            self._write_json(self.state_file, data)

    def has_users(self) -> bool:
        with self._lock:
            data = self._read_json(self.state_file, {})
            return bool(data.get("users"))

    def list_users(self) -> list[dict[str, Any]]:
        with self._lock:
            data = self._read_json(self.state_file, {})
            safe: list[dict[str, Any]] = []
            for u in data.get("users", []):
                safe.append(
                    {
                        "username": u.get("username", ""),
                        "display_name": u.get("display_name") or u.get("username", ""),
                        "role": u.get("role", "member"),
                        "enabled": bool(u.get("enabled", True)),
                        "created_at": u.get("created_at", ""),
                    }
                )
            return safe

    def get_user(self, username: str) -> dict[str, Any] | None:
        target = username.strip().lower()
        for u in self.list_users():
            if u["username"].lower() == target:
                return u
        return None

    def authenticate_user(self, username: str, password: str) -> dict[str, Any] | None:
        uname = (username or "").strip().lower()
        with self._lock:
            data = self._read_json(self.state_file, {})
            users = data.get("users", [])
            for u in users:
                if not u.get("enabled", True):
                    continue
                u_name = str(u.get("username", "")).lower()
                if (uname and u_name == uname) or (not uname and u.get("role") == "admin"):
                    if verify_password(password, str(u.get("password_hash", ""))):
                        return {
                            "username": u["username"],
                            "display_name": u.get("display_name") or u["username"],
                            "role": u.get("role", "member"),
                        }
        return None

    def create_user(
        self,
        username: str,
        password: str,
        *,
        display_name: str = "",
        role: str = "member",
    ) -> tuple[bool, str]:
        uname = username.strip()
        if not re.fullmatch(r"[A-Za-z0-9_\-\u4e00-\u9fff]{2,32}", uname):
            return False, "用户名需为 2~32 位中英文、数字或下划线"
        if len(password) < 4:
            return False, "密码至少需要 4 位"
        role_val = "admin" if role == "admin" else "member"

        with self._lock:
            data = self._read_json(self.state_file, {"users": [], "tasks": []})
            users = data.setdefault("users", [])
            if any(str(u.get("username", "")).lower() == uname.lower() for u in users):
                return False, f"用户名 {uname} 已存在"
            users.append(
                {
                    "username": uname,
                    "display_name": (display_name or uname).strip()[:24],
                    "role": role_val,
                    "password_hash": hash_password(password),
                    "enabled": True,
                    "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                }
            )
            self._write_json(self.state_file, data)
            return True, f"已创建账号 {uname}"

    def update_user(
        self,
        username: str,
        *,
        password: str | None = None,
        display_name: str | None = None,
        enabled: bool | None = None,
        role: str | None = None,
    ) -> tuple[bool, str]:
        target = username.strip().lower()
        with self._lock:
            data = self._read_json(self.state_file, {"users": []})
            users = data.get("users", [])
            found = None
            for u in users:
                if str(u.get("username", "")).lower() == target:
                    found = u
                    break
            if not found:
                return False, f"未找到用户 {username}"

            active_admins = [u for u in users if u.get("role") == "admin" and u.get("enabled", True)]
            is_last_admin = found in active_admins and len(active_admins) == 1

            if enabled is False and is_last_admin:
                return False, "不能禁用最后一个管理员账号"
            if role == "member" and is_last_admin:
                return False, "不能降级最后一个管理员账号"

            if password is not None and password != "":
                if len(password) < 4:
                    return False, "新密码至少需要 4 位"
                found["password_hash"] = hash_password(password)
            if display_name is not None and display_name.strip():
                found["display_name"] = display_name.strip()[:24]
            if enabled is not None:
                found["enabled"] = bool(enabled)
            if role in {"admin", "member"}:
                found["role"] = role

            self._write_json(self.state_file, data)
            return True, f"已更新账号 {found['username']}"

    def delete_user(self, username: str, *, acting_user: str = "") -> tuple[bool, str]:
        target = username.strip().lower()
        if acting_user and target == acting_user.strip().lower():
            return False, "不能删除当前正在登录的账号"
        with self._lock:
            data = self._read_json(self.state_file, {"users": []})
            users = data.get("users", [])
            found = next((u for u in users if str(u.get("username", "")).lower() == target), None)
            if not found:
                return False, f"未找到用户 {username}"
            active_admins = [u for u in users if u.get("role") == "admin" and u.get("enabled", True)]
            if found in active_admins and len(active_admins) == 1:
                return False, "不能删除最后一个管理员账号"
            data["users"] = [u for u in users if u is not found]
            self._write_json(self.state_file, data)
            return True, f"已删除账号 {found['username']}"

    # ---------- Cookie, search sources, tasks & channels ----------

    def get_cookie(self, fallback: str = "") -> str:
        with self._lock:
            data = self._read_json(self.state_file, {})
            return str(data.get("cookie") or fallback or "").strip()

    def set_cookie(self, cookie: str) -> None:
        cleaned = cookie.strip()
        if cleaned.lower().startswith("cookie:"):
            cleaned = cleaned[7:].strip()
        with self._lock:
            data = self._read_json(self.state_file, {"tasks": [], "users": [], "last_sign_date": ""})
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
            data = self._read_json(self.state_file, {"cookie": "", "tasks": [], "users": [], "last_sign_date": ""})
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
            data = self._read_json(self.state_file, {"tasks": [], "users": [], "cookie": ""})
            data["last_sign_date"] = date_str
            self._write_json(self.state_file, data)

    def list_tasks(self) -> list[dict[str, Any]]:
        with self._lock:
            data = self._read_json(self.state_file, {})
            return list(data.get("tasks", []))

    def add_task(
        self,
        name: str,
        share_url: str,
        save_path: str,
        *,
        added_by: str = "admin",
    ) -> tuple[bool, str]:
        with self._lock:
            data = self._read_json(self.state_file, {"cookie": "", "tasks": [], "users": [], "last_sign_date": ""})
            tasks = data.setdefault("tasks", [])
            for t in tasks:
                if t.get("share_url") == share_url:
                    return False, "该分享链接已在每日追更列表中"
            tasks.append(
                {
                    "id": secrets.token_hex(4),
                    "name": name,
                    "share_url": share_url,
                    "save_path": save_path,
                    "added_by": added_by or "admin",
                    "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                    "enabled": True,
                }
            )
            self._write_json(self.state_file, data)
            return True, "已加入每日追更列表"

    def set_task_pending_replacement(
        self, task_id: str, old_share_url: str, candidates: list[dict[str, Any]]
    ) -> str | None:
        with self._lock:
            data = self._read_json(self.state_file, {"tasks": []})
            tasks = data.get("tasks", [])
            _ensure_task_ids(tasks)
            target = next(
                (t for t in tasks if (task_id and t.get("id") == task_id) or t.get("share_url") == old_share_url),
                None,
            )
            if not target:
                return None
            proposal_id = secrets.token_hex(4)
            target["pending_replacement"] = {
                "proposal_id": proposal_id,
                "old_share_url": old_share_url,
                "detected_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                "candidates": candidates,
            }
            self._write_json(self.state_file, data)
            return proposal_id

    def clear_task_pending_replacement(
        self,
        key: str,
        *,
        requester: str | None = None,
        is_admin: bool = True,
    ) -> tuple[bool, str]:
        with self._lock:
            data = self._read_json(self.state_file, {"tasks": []})
            tasks = data.get("tasks", [])
            task = _find_task_by_key(tasks, key)
            if not task:
                return False, "未找到该任务"
            if not _can_manage_task(task, requester, is_admin):
                return False, "仅可操作自己添加的追更任务"
            task.pop("pending_replacement", None)
            self._write_json(self.state_file, data)
            return True, str(task.get("name", ""))

    def replace_task_share_url(
        self,
        key: str,
        candidate_index: int = 0,
        *,
        new_share_url: str = "",
        requester: str | None = None,
        is_admin: bool = True,
    ) -> tuple[bool, str, dict[str, Any] | None]:
        with self._lock:
            data = self._read_json(self.state_file, {"tasks": []})
            tasks = data.get("tasks", [])
            task = _find_task_by_key(tasks, key)
            if not task:
                return False, "未找到该任务或替换请求已过期", None
            if not _can_manage_task(task, requester, is_admin):
                return False, "仅可操作自己添加的追更任务", None

            target_url = new_share_url.strip()
            if not target_url:
                pending = task.get("pending_replacement") or {}
                cands = pending.get("candidates") or []
                if not (0 <= candidate_index < len(cands)):
                    return False, "候选链接已失效或不存在", None
                target_url = str(cands[candidate_index].get("share_url", "")).strip()
                if not target_url:
                    return False, "候选链接已失效或不存在", None

            task["share_url"] = target_url
            task["updated_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
            task.pop("pending_replacement", None)
            self._write_json(self.state_file, data)
            return True, f"已替换《{task.get('name', '')}》的分享链接", dict(task)

    def remove_task(
        self,
        index: int,
        *,
        requester: str | None = None,
        is_admin: bool = True,
    ) -> tuple[bool, str]:
        with self._lock:
            data = self._read_json(self.state_file, {})
            tasks = data.get("tasks", [])
            if not (0 <= index < len(tasks)):
                return False, "未找到该任务"
            task = tasks[index]
            if not is_admin:
                owner = str(task.get("added_by") or "admin").lower()
                if not requester or owner != requester.strip().lower():
                    return False, "仅可删除自己添加的追更任务"
            removed = tasks.pop(index)
            data["tasks"] = tasks
            self._write_json(self.state_file, data)
            return True, str(removed.get("name", ""))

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
