"""Standalone Quark Netdisk API client for TeleQuark."""

from __future__ import annotations

import os
import re
import time
import urllib.parse
from dataclasses import dataclass, field
from typing import Any

import requests

QUARK_BASE_URL = "https://drive-pc.quark.cn"
QUARK_ACT_URL = "https://drive-m.quark.cn"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)
VIDEO_EXTENSIONS = {
    ".mp4",
    ".mkv",
    ".avi",
    ".mov",
    ".flv",
    ".wmv",
    ".ts",
    ".m2ts",
    ".webm",
    ".rmvb",
    ".mpg",
    ".mpeg",
}


class QuarkAuthError(RuntimeError):
    """Raised when Quark Netdisk Cookie is missing or expired."""


@dataclass
class ShareInfo:
    pwd_id: str
    passcode: str
    pdir_fid: str
    stoken: str
    items: list[dict[str, Any]] = field(default_factory=list)
    video_count: int = 0
    sample_file: str = ""

    @property
    def preview_name(self) -> str:
        if not self.items:
            return ""
        return str(self.items[0].get("file_name", ""))


@dataclass
class SaveSummary:
    save_path: str
    saved_files: list[str] = field(default_factory=list)
    skipped_existing: int = 0
    skipped_filtered: int = 0
    errors: list[str] = field(default_factory=list)
    share_expired: bool = False


def sanitize_folder_name(name: str) -> str:
    """Convert an arbitrary show/movie title into a clean folder name."""
    cleaned = re.sub(r'[\\/:*?"<>|\r\n\t]+', " ", str(name or "")).strip()
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" .")
    return cleaned[:50] or "未命名影视"


def extract_share_url(url: str) -> tuple[str | None, str, str]:
    """Parse (pwd_id, passcode, pdir_fid) from a Quark share URL."""
    m_id = re.search(r"/s/([A-Za-z0-9]+)", url)
    pwd_id = m_id.group(1) if m_id else None

    m_pwd = re.search(r"[?&]pwd=([A-Za-z0-9]+)", url)
    passcode = m_pwd.group(1) if m_pwd else ""

    pdir_fid = "0"
    m_fids = re.findall(r"/([a-fA-F0-9]{32})(?:-|$|/)", url)
    if m_fids:
        pdir_fid = m_fids[-1]
    return pwd_id, passcode, pdir_fid


def should_exclude_file(
    filename: str,
    exclude_keywords: list[str],
    exclude_extensions: list[str],
) -> bool:
    """Return True if a file should be filtered out (ads, promos, extras, etc.)."""
    lower = filename.lower()
    _, ext = os.path.splitext(lower)
    if ext and ext in {e.lower() for e in exclude_extensions}:
        return True
    for kw in exclude_keywords:
        if kw and kw.lower() in lower:
            return True
    return False


class QuarkClient:
    """Minimal, self-contained Quark Netdisk HTTP client."""

    def __init__(self, cookie: str, timeout: int = 15) -> None:
        self.cookie = cookie.strip()
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update(
            {
                "Cookie": self.cookie,
                "User-Agent": USER_AGENT,
                "Referer": "https://pan.quark.cn/",
                "Origin": "https://pan.quark.cn",
                "Accept": "application/json, text/plain, */*",
            }
        )

    def _request(
        self,
        method: str,
        path: str,
        *,
        base_url: str = QUARK_BASE_URL,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if not self.cookie:
            raise QuarkAuthError("未配置夸克 Cookie")
        q = {"pr": "ucpro", "fr": "pc", "uc_param_str": ""}
        if params:
            q.update(params)
        url = f"{base_url}{path}"
        resp = self.session.request(
            method, url, params=q, json=json_body, timeout=self.timeout
        )
        data = resp.json()
        if resp.status_code == 401 or data.get("status") == 401 or data.get("code") == 31001:
            raise QuarkAuthError("夸克 Cookie 已失效，请发送 /setcookie 更新")
        return data

    def check_account(self) -> dict[str, Any]:
        """Verify Cookie and return account nickname and quota info."""
        resp = self.session.get(
            "https://pan.quark.cn/account/info",
            params={"fr": "pc", "platform": "pc"},
            timeout=self.timeout,
        )
        data = resp.json()
        if not data.get("success") or not data.get("data"):
            raise QuarkAuthError("夸克 Cookie 已失效，请更新")
        info = data["data"]
        cap = self._request("GET", "/1/clouddrive/member", params={"fetch_subscribe": "true"})
        cap_data = cap.get("data", {})
        return {
            "nickname": info.get("nickname", "未知用户"),
            "vip": cap_data.get("member_type", "NORMAL"),
            "used_gb": round(cap_data.get("use_capacity", 0) / (1024**3), 2),
            "total_gb": round(cap_data.get("total_capacity", 0) / (1024**3), 2),
        }

    def daily_sign(self) -> tuple[bool, str]:
        """Run Quark daily growth check-in."""
        info = self._request("GET", "/1/clouddrive/capacity/growth/info", base_url=QUARK_ACT_URL)
        if info.get("status") != 200:
            return False, f"查询签到状态失败: {info.get('message', 'unknown')}"
        cap_sign = info.get("data", {}).get("cap_sign", {})
        if cap_sign.get("sign_daily"):
            mb = round(cap_sign.get("sign_daily_reward", 0) / (1024**2), 1)
            return True, f"今日已签到（已领 {mb} MB）"
        res = self._request(
            "POST",
            "/1/clouddrive/capacity/growth/sign",
            base_url=QUARK_ACT_URL,
            json_body={"sign_cyclic": True},
        )
        if res.get("status") == 200:
            mb = round(res.get("data", {}).get("sign_daily_reward", 0) / (1024**2), 1)
            return True, f"签到成功 +{mb} MB"
        return False, f"签到失败: {res.get('message', 'unknown')}"

    def inspect_share(self, share_url: str) -> ShareInfo | None:
        """Check whether a Quark share link is alive and list top-level items."""
        pwd_id, passcode, pdir_fid = extract_share_url(share_url)
        if not pwd_id:
            return None
        st = self._request(
            "POST",
            "/1/clouddrive/share/sharepage/token",
            json_body={"pwd_id": pwd_id, "passcode": passcode},
        )
        if st.get("status") != 200 or not st.get("data", {}).get("stoken"):
            return None
        stoken = st["data"]["stoken"]
        items = self.list_share_dir(pwd_id, stoken, pdir_fid)
        if not items:
            return None
        return ShareInfo(
            pwd_id=pwd_id,
            passcode=passcode,
            pdir_fid=pdir_fid,
            stoken=stoken,
            items=items,
        )

    def inspect_share_deep(
        self, share_url: str, *, max_depth: int = 2, max_dir_probes: int = 6
    ) -> ShareInfo | None:
        """Inspect a share and pierce wrapper folders to count real video files and sample filename."""
        info = self.inspect_share(share_url)
        if not info:
            return None

        video_files: list[str] = []
        other_files: list[str] = []
        queue: list[tuple[list[dict[str, Any]], int]] = [(info.items, 0)]
        probes = 0

        while queue:
            entries, depth = queue.pop(0)
            for item in entries:
                fname = str(item.get("file_name", ""))
                if item.get("dir"):
                    if depth < max_depth and probes < max_dir_probes:
                        probes += 1
                        try:
                            sub_items = self.list_share_dir(
                                info.pwd_id, info.stoken, str(item["fid"])
                            )
                        except Exception:
                            sub_items = []
                        if sub_items:
                            queue.append((sub_items, depth + 1))
                else:
                    _, ext = os.path.splitext(fname.lower())
                    if ext in VIDEO_EXTENSIONS:
                        video_files.append(fname)
                    elif fname:
                        other_files.append(fname)

        info.video_count = len(video_files) if video_files else len(other_files)
        info.sample_file = (
            video_files[0]
            if video_files
            else (other_files[0] if other_files else info.preview_name)
        )
        return info

    def list_share_dir(self, pwd_id: str, stoken: str, pdir_fid: str = "0") -> list[dict[str, Any]]:
        """List all items in a Quark share directory (paginated)."""
        items: list[dict[str, Any]] = []
        page = 1
        while True:
            res = self._request(
                "GET",
                "/1/clouddrive/share/sharepage/detail",
                params={
                    "pwd_id": pwd_id,
                    "stoken": stoken,
                    "pdir_fid": pdir_fid,
                    "force": "0",
                    "_page": str(page),
                    "_size": "100",
                    "_fetch_banner": "0",
                    "_fetch_share": "0",
                    "_fetch_total": "1",
                    "_sort": "file_type:asc,file_name:asc",
                },
            )
            if res.get("status") != 200:
                break
            batch = res.get("data", {}).get("list", [])
            items.extend(batch)
            total = res.get("metadata", {}).get("_total", len(items))
            if len(items) >= total or not batch:
                break
            page += 1
        return items

    def list_my_dir(self, pdir_fid: str = "0") -> list[dict[str, Any]]:
        """List all items in a folder of the user's own Quark drive."""
        items: list[dict[str, Any]] = []
        page = 1
        while True:
            res = self._request(
                "GET",
                "/1/clouddrive/file/sort",
                params={
                    "pdir_fid": pdir_fid,
                    "_page": str(page),
                    "_size": "100",
                    "_fetch_total": "1",
                    "_fetch_sub_dirs": "0",
                    "_sort": "file_type:asc,file_name:asc",
                },
            )
            if res.get("status") != 200:
                break
            batch = res.get("data", {}).get("list", [])
            items.extend(batch)
            total = res.get("metadata", {}).get("_total", len(items))
            if len(items) >= total or not batch:
                break
            page += 1
        return items

    def get_fids_by_paths(self, paths: list[str]) -> dict[str, str]:
        res = self._request("POST", "/1/clouddrive/file/info/path_list", json_body={"file_path": paths})
        result: dict[str, str] = {}
        for item in res.get("data", []):
            if item.get("file_path") and item.get("fid"):
                result[item["file_path"]] = item["fid"]
        return result

    def mkdir(self, dir_path: str) -> str:
        res = self._request(
            "POST",
            "/1/clouddrive/file",
            json_body={
                "pdir_fid": "0",
                "file_name": "",
                "dir_path": dir_path,
                "dir_init_lock": False,
            },
        )
        if res.get("code") == 0 and res.get("data", {}).get("fid"):
            return str(res["data"]["fid"])
        raise RuntimeError(f"创建夸克目录 {dir_path} 失败: {res.get('message', res)}")

    def ensure_dir(self, dir_path: str) -> str:
        norm = re.sub(r"/{2,}", "/", "/" + dir_path.strip("/"))
        if norm == "/":
            return "0"
        existing = self.get_fids_by_paths([norm])
        if norm in existing:
            return existing[norm]
        return self.mkdir(norm)

    def _save_batch(
        self,
        pwd_id: str,
        stoken: str,
        to_pdir_fid: str,
        fids: list[str],
        fid_tokens: list[str],
    ) -> tuple[bool, str]:
        res = self._request(
            "POST",
            "/1/clouddrive/share/sharepage/save",
            json_body={
                "fid_list": fids,
                "fid_token_list": fid_tokens,
                "to_pdir_fid": to_pdir_fid,
                "pwd_id": pwd_id,
                "stoken": stoken,
                "pdir_fid": "0",
                "scene": "link",
            },
        )
        if res.get("code") != 0:
            return False, str(res.get("message", "转存请求被拒绝"))
        task_id = res.get("data", {}).get("task_id")
        if not task_id:
            return True, "ok"

        for retry in range(20):
            time.sleep(1.0)
            q = self._request(
                "GET",
                "/1/clouddrive/task",
                params={"task_id": task_id, "retry_index": str(retry)},
            )
            if q.get("code") != 0:
                return False, str(q.get("message", "转存任务查询失败"))
            status = q.get("data", {}).get("status")
            if status == 2:
                return True, "ok"
            if status == 3:
                return False, str(q.get("data", {}).get("message", "转存失败"))
        return False, "转存超时"

    def save_share_recursive(
        self,
        share_url: str,
        target_dir: str,
        *,
        exclude_keywords: list[str] | None = None,
        exclude_extensions: list[str] | None = None,
        max_depth: int = 4,
    ) -> SaveSummary:
        """Recursively sync non-existing, non-filtered files from a Quark share into target_dir."""
        ex_kw = exclude_keywords or []
        ex_ext = exclude_extensions or []
        norm_target = re.sub(r"/{2,}", "/", "/" + target_dir.strip("/"))
        summary = SaveSummary(save_path=norm_target)

        share = self.inspect_share(share_url)
        if not share:
            summary.share_expired = True
            summary.errors.append("分享链接已失效或需要提取码")
            return summary

        root_fid = self.ensure_dir(norm_target)

        def walk(share_pdir_fid: str, dest_dir_path: str, dest_pdir_fid: str, depth: int) -> None:
            if depth > max_depth:
                return
            src_items = (
                share.items
                if (depth == 0 and share_pdir_fid == share.pdir_fid)
                else self.list_share_dir(share.pwd_id, share.stoken, share_pdir_fid)
            )
            dst_items = self.list_my_dir(dest_pdir_fid)
            dst_file_names = {x.get("file_name") for x in dst_items if not x.get("dir")}
            dst_subdirs = {x.get("file_name"): x.get("fid") for x in dst_items if x.get("dir")}

            to_save_fids: list[str] = []
            to_save_tokens: list[str] = []
            to_save_names: list[str] = []

            for item in src_items:
                fname = str(item.get("file_name", ""))
                if item.get("dir"):
                    if should_exclude_file(fname, ex_kw, []):
                        summary.skipped_filtered += 1
                        continue
                    sub_path = f"{dest_dir_path}/{fname}"
                    sub_fid = dst_subdirs.get(fname) or self.ensure_dir(sub_path)
                    walk(str(item["fid"]), sub_path, sub_fid, depth + 1)
                else:
                    if should_exclude_file(fname, ex_kw, ex_ext):
                        summary.skipped_filtered += 1
                        continue
                    if fname in dst_file_names:
                        summary.skipped_existing += 1
                        continue
                    to_save_fids.append(str(item["fid"]))
                    to_save_tokens.append(str(item.get("share_fid_token", "")))
                    to_save_names.append(fname)

            # Save in batches of 50 to avoid Quark API limits
            for start in range(0, len(to_save_fids), 50):
                b_fids = to_save_fids[start : start + 50]
                b_toks = to_save_tokens[start : start + 50]
                b_names = to_save_names[start : start + 50]
                ok, msg = self._save_batch(
                    share.pwd_id, share.stoken, dest_pdir_fid, b_fids, b_toks
                )
                if ok:
                    summary.saved_files.extend(b_names)
                else:
                    summary.errors.append(f"{dest_dir_path}: {msg}")

        walk(share.pdir_fid, norm_target, root_fid, 0)
        return summary
