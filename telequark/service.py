"""Shared core service and text-command router used by Web UI, Feishu, DingTalk, Telegram, and Cron."""

from __future__ import annotations

import html
import logging
import re
import threading
import time
from typing import Any, Callable

from .config import Settings, StateStore
from .discover import CATEGORIES, fetch_trending, resolve_category_from_text
from .notify import Notifier
from .quark_client import QuarkAuthError, QuarkClient, SaveSummary, sanitize_folder_name
from .search import SearchResult, search_quark_links

logger = logging.getLogger("telequark.service")


def format_save_summary(summary: SaveSummary) -> str:
    lines: list[str] = []
    if summary.saved_files:
        lines.append(f"🆕 新增转存 {len(summary.saved_files)} 个文件：")
        for name in summary.saved_files[:8]:
            lines.append(f"  • {name}")
        if len(summary.saved_files) > 8:
            lines.append(f"  ... 等共 {len(summary.saved_files)} 个")
    else:
        lines.append("ℹ️ 没有新增文件（可能已全部存在）")
    if summary.skipped_existing:
        lines.append(f"⏭ 跳过已存在：{summary.skipped_existing} 个")
    if summary.skipped_filtered:
        lines.append(f"🧹 过滤广告/花絮：{summary.skipped_filtered} 个")
    if summary.errors:
        lines.append("❌ 错误：" + "; ".join(summary.errors[:3]))
    return "\n".join(lines)


class TeleQuarkService:
    """Central business service shared across all frontends."""

    def __init__(
        self,
        settings: Settings,
        store: StateStore,
        notifier: Notifier,
        next_run_getter: Callable[[], str] | None = None,
    ) -> None:
        self.settings = settings
        self.store = store
        self.notifier = notifier
        self.next_run_getter = next_run_getter or (lambda: "未调度")
        self._user_cache: dict[str, dict[str, Any]] = {}
        self._cache_lock = threading.Lock()

    def get_quark(self) -> QuarkClient:
        return QuarkClient(self.store.get_cookie(self.settings.quark_cookie))

    def has_search_sources(self) -> bool:
        pansou_url, custom_url = self.store.get_search_urls(
            self.settings.pansou_url, self.settings.custom_search_url
        )
        channels = self.store.list_channels(enabled_only=True)
        return bool(pansou_url or custom_url or channels)

    def search(self, keyword: str) -> list[SearchResult]:
        pansou_url, custom_url = self.store.get_search_urls(
            self.settings.pansou_url, self.settings.custom_search_url
        )
        channels = self.store.list_channels(enabled_only=True)
        quark = self.get_quark()
        return search_quark_links(
            keyword,
            channels,
            quark_client=quark if quark.cookie else None,
            channel_base=self.settings.tg_channel_base,
            pansou_url=pansou_url,
            custom_search_url=custom_url,
            proxies=self.settings.requests_proxies,
            max_results=self.settings.max_search_results,
        )

    def inspect_direct_link(self, raw_text: str) -> SearchResult | None:
        m_url = re.search(
            r"https?://pan\.quark\.cn/s/[A-Za-z0-9]+(?:\?pwd=[A-Za-z0-9]+)?", raw_text
        )
        if not m_url:
            return None
        share_url = m_url.group(0)
        if "pwd=" not in share_url:
            m_pwd = re.search(r"(?:提取码|密码|口令)\s*[:：]?\s*([A-Za-z0-9]{4})\b", raw_text)
            if m_pwd:
                share_url += f"?pwd={m_pwd.group(1)}"
        info = self.get_quark().inspect_share(share_url)
        if not info:
            return None
        name = sanitize_folder_name(info.preview_name or "夸克分享资源")
        return SearchResult(
            pwd_id=info.pwd_id,
            share_url=share_url,
            title=name,
            date=time.strftime("%Y-%m-%d"),
            channel="直接链接",
            item_count=len(info.items),
            preview=info.preview_name[:35],
        )

    def save_or_subscribe(
        self,
        title_or_keyword: str,
        share_url: str,
        *,
        subscribe: bool = False,
        added_by: str = "admin",
    ) -> tuple[str, SaveSummary, str]:
        """Save share_url into SAVE_BASE_DIR/<folder>, optionally subscribing for daily sync."""
        folder = sanitize_folder_name(title_or_keyword)
        save_path = f"{self.settings.save_base_dir}/{folder}"
        sub_msg = ""
        if subscribe:
            _, sub_msg = self.store.add_task(folder, share_url, save_path, added_by=added_by)
        summary = self.get_quark().save_share_recursive(
            share_url,
            save_path,
            exclude_keywords=self.settings.exclude_keywords,
            exclude_extensions=self.settings.exclude_extensions,
        )
        return save_path, summary, sub_msg

    def run_scheduled_sync(self, *, manual: bool = False) -> str:
        """Execute daily Quark sign-in and all subscribed auto-follow tasks (returns plain report)."""
        cookie = self.store.get_cookie(self.settings.quark_cookie)
        if not cookie:
            msg = "⚠️ 未配置夸克 Cookie，请在 Web 面板或通过 /setcookie 设置。"
            if not manual:
                self.notifier.send_all("TeleQuark 提醒", msg)
            return msg

        quark = QuarkClient(cookie)
        today = time.strftime("%Y-%m-%d")
        sign_note = ""

        try:
            quark.check_account()
            if self.store.get_last_sign_date() != today:
                ok, smsg = quark.daily_sign()
                if ok:
                    self.store.set_last_sign_date(today)
                sign_note = f"📅 夸克签到：{smsg}"
        except QuarkAuthError as exc:
            alert = f"⚠️ {exc}"
            self.notifier.send_all(
                "TeleQuark Cookie 失效提醒", str(exc), tg_html=f"<b>{html.escape(alert)}</b>"
            )
            return alert
        except Exception as exc:
            logger.exception("Account check failed")
            return f"❌ 检查夸克账号异常：{exc}"

        tasks = [t for t in self.store.list_tasks() if t.get("enabled", True)]
        if not tasks:
            base = "📋 当前没有启用的追更任务。"
            return f"{sign_note}\n{base}".strip()

        updated_blocks: list[str] = []
        error_blocks: list[str] = []
        total_saved = 0

        for t in tasks:
            name = str(t.get("name", "未命名"))
            share_url = str(t.get("share_url", ""))
            save_path = str(t.get("save_path", f"{self.settings.save_base_dir}/{name}"))
            try:
                summary = quark.save_share_recursive(
                    share_url,
                    save_path,
                    exclude_keywords=self.settings.exclude_keywords,
                    exclude_extensions=self.settings.exclude_extensions,
                )
                if summary.saved_files:
                    total_saved += len(summary.saved_files)
                    preview = "、".join(summary.saved_files[:3])
                    if len(summary.saved_files) > 3:
                        preview += f" 等共 {len(summary.saved_files)} 个"
                    updated_blocks.append(f"• 《{name}》新增 {len(summary.saved_files)} 个：{preview}")
                if summary.errors:
                    error_blocks.append(f"• 《{name}》出错：{'; '.join(summary.errors)}")
            except QuarkAuthError as exc:
                self.notifier.send_all("TeleQuark Cookie 失效提醒", str(exc))
                return f"⚠️ {exc}"
            except Exception as exc:
                logger.exception("Task %s failed", name)
                error_blocks.append(f"• 《{name}》异常：{exc}")

        lines: list[str] = []
        if sign_note:
            lines.append(sign_note)
        if updated_blocks:
            lines.append(f"✅ 本次共转存 {total_saved} 个新文件：")
            lines.extend(updated_blocks)
        else:
            lines.append(f"ℹ️ 已检查 {len(tasks)} 个追更任务，暂无新更新。")
        if error_blocks:
            lines.append("⚠️ 异常任务：")
            lines.extend(error_blocks)

        report = "\n".join(lines)
        if not manual and (updated_blocks or error_blocks or self.settings.notify_on_no_update):
            title = f"TeleQuark 更新了 {total_saved} 个文件" if updated_blocks else "TeleQuark 追更提醒"
            self.notifier.send_all(
                title, report, tg_html=f"<b>{html.escape(title)}</b>\n<pre>{html.escape(report)}</pre>"
            )
        return report

    def get_status_dict(self) -> dict[str, Any]:
        pansou_url, custom_url = self.store.get_search_urls(
            self.settings.pansou_url, self.settings.custom_search_url
        )
        return {
            "save_base_dir": self.settings.save_base_dir,
            "task_count": len(self.store.list_tasks()),
            "channel_count": len(self.store.list_channels(enabled_only=True)),
            "cron_schedule": self.settings.cron_schedule,
            "next_run": self.next_run_getter(),
            "has_cookie": bool(self.store.get_cookie(self.settings.quark_cookie)),
            "pansou_url": pansou_url,
            "custom_search_url": custom_url,
            "bark_configured": bool(self.settings.bark_url),
        }

    # ---------- Shared conversational command router (Feishu / DingTalk) ----------

    def handle_plain_chat_command(self, user_key: str, raw_text: str) -> str:
        """Process plain-text chat messages for Feishu and DingTalk bots."""
        text = raw_text.strip()
        if not text:
            return ""

        low = text.lower()
        if low in {"/start", "/help", "帮助", "help"}:
            return (
                "🎬 TeleQuark 夸克追剧助手\n\n"
                "【极简用法】\n"
                "1️⃣ 直接发片名（如：现在就出发 4）→ 搜夸克有效资源\n"
                "2️⃣ 看到编号列表后，回复【1】单次转存，回复【1+】转存并加入每日追更\n"
                "3️⃣ 直接发送夸克分享链接 → 同样回复【1】存一次 / 【1+】加追更\n\n"
                "【常用命令】\n"
                "• /hot — 查看豆瓣热门综艺与影视推荐\n"
                "• /tasks — 查看每日追更列表\n"
                "• /del 编号 — 删除指定追更任务\n"
                "• /run — 立即运行全部追更\n"
                "• /sign — 查看夸克容量并每日签到\n"
                "• /status — 查看运行状态\n"
                "• /setcookie <Cookie> — 更新夸克 Cookie"
            )

        if low.startswith("/hot"):
            arg = text[4:].strip()
            cat_key = resolve_category_from_text(arg)
            cat_label = CATEGORIES[cat_key]["label"]
            items = fetch_trending(cat_key, limit=10)
            if not items:
                return f"😕 暂时拉取不到「{cat_label}」榜单，请稍后再试。"
            lines = [f"🔥 豆瓣【{cat_label}】Top 10："]
            for i, it in enumerate(items, 1):
                rate = f" ⭐{it['rate']}" if it.get("rate") else ""
                lines.append(f"{i}. {it['title']}{rate}")
            lines.append("\n💡 直接复制想看的片名发给我即可搜资源；也可发 /hot 电影、/hot 国产剧、/hot 动漫")
            return "\n".join(lines)

        if low.startswith("/status"):
            st = self.get_status_dict()
            return (
                "📊 TeleQuark 运行状态\n"
                f"• 保存根目录：{st['save_base_dir']}\n"
                f"• 每日追更数：{st['task_count']}\n"
                f"• 已配频道数：{st['channel_count']}\n"
                f"• PanSou 源：{'已配置' if st['pansou_url'] else '未配置'}\n"
                f"• 自定义源：{'已配置' if st['custom_search_url'] else '未配置'}\n"
                f"• 定时规则：{st['cron_schedule']}\n"
                f"• 下次自动运行：{st['next_run']}"
            )

        if low.startswith("/tasks"):
            tasks = self.store.list_tasks()
            if not tasks:
                return "📋 当前每日追更列表为空。发片名或夸克链接，回复「1+」即可添加。"
            lines = [f"📋 当前每日追更（共 {len(tasks)} 个，定时 {self.settings.cron_schedule}）："]
            for i, t in enumerate(tasks, 1):
                lines.append(f"{i}. {t.get('name')} -> {t.get('save_path')}")
            lines.append("\n回复 /del 编号 可删除任务（例如 /del 1）")
            return "\n".join(lines)

        if low.startswith("/del "):
            arg = text.split(None, 1)[1].strip()
            if not arg.isdigit():
                return "用法：/del 编号（例如 /del 1）"
            ok, name = self.store.remove_task(int(arg) - 1)
            return f"🗑 已从每日追更移除：{name}" if ok else "❌ 未找到对应编号的任务。"

        if low.startswith("/run"):
            return self.run_scheduled_sync(manual=True)

        if low.startswith("/sign"):
            try:
                qk = self.get_quark()
                acct = qk.check_account()
                _, smsg = qk.daily_sign()
                return (
                    f"👤 夸克账号：{acct['nickname']} ({acct['vip']})\n"
                    f"💾 容量：{acct['used_gb']} GB / {acct['total_gb']} GB\n"
                    f"📅 签到：{smsg}"
                )
            except Exception as exc:
                return f"❌ 查询失败：{exc}"

        if low.startswith("/setcookie"):
            parts = text.split(None, 1)
            if len(parts) < 2 or not parts[1].strip():
                return "用法：/setcookie 你的完整夸克Cookie"
            ck = parts[1].strip()
            if ck.lower().startswith("cookie:"):
                ck = ck[7:].strip()
            try:
                acct = QuarkClient(ck).check_account()
                self.store.set_cookie(ck)
                return f"✅ 夸克 Cookie 已更新并验证有效（账号：{acct['nickname']}）"
            except Exception as exc:
                return f"❌ Cookie 验证失败：{exc}"

        if low.startswith("/addchannel"):
            parts = text.split(None, 2)
            if len(parts) < 2:
                return "用法：/addchannel 频道ID 显示名"
            _, msg = self.store.add_channel(parts[1], parts[2] if len(parts) > 2 else parts[1])
            return f"📡 {msg}"

        if low.startswith("/delchannel"):
            parts = text.split(None, 1)
            if len(parts) < 2:
                return "用法：/delchannel 频道ID"
            _, msg = self.store.remove_channel(parts[1])
            return f"📡 {msg}"

        # Selection reply: "1" (save once) or "1+" / "1 追更" (save + subscribe)
        m_sel = re.fullmatch(r"([1-9]|10)\s*(\+|追更)?", text)
        if m_sel:
            idx = int(m_sel.group(1)) - 1
            subscribe = bool(m_sel.group(2))
            with self._cache_lock:
                entry = self._user_cache.get(user_key)
            if not entry or (time.time() - entry["ts"] > 1800):
                return "⏳ 上次搜索结果已过期，请重新发送片名或夸克链接。"
            items: list[SearchResult] = entry["items"]
            if idx >= len(items):
                return f"❌ 编号超出范围，当前仅有 1~{len(items)}。"
            chosen = items[idx]
            try:
                save_path, summary, sub_msg = self.save_or_subscribe(
                    entry["keyword"], chosen.share_url, subscribe=subscribe
                )
                label = "转存并加入每日追更" if subscribe else "单次转存"
                sub_line = f"\n🔁 {sub_msg}（定时：{self.settings.cron_schedule}）" if subscribe else ""
                icon = "✅" if not summary.errors else "⚠️"
                return (
                    f"{icon} {label}完成！\n"
                    f"📂 目录：{save_path}{sub_line}\n"
                    f"📺 去 NAS 影视墙刷新即可观看\n\n"
                    f"{format_save_summary(summary)}"
                )
            except Exception as exc:
                return f"❌ 转存出错：{exc}"

        # Direct Quark share link
        if "pan.quark.cn/s/" in text:
            try:
                res = self.inspect_direct_link(text)
            except Exception as exc:
                return f"⚠️ 解析失败：{exc}"
            if not res:
                return "❌ 该夸克分享链接已失效或缺少提取码。"
            with self._cache_lock:
                self._user_cache[user_key] = {"ts": time.time(), "keyword": res.title, "items": [res]}
            return (
                f"🔗 已识别有效夸克链接\n"
                f"1. {res.preview or res.title}（共 {res.item_count} 项）\n"
                f"📂 保存路径：{self.settings.save_base_dir}/{res.title}\n\n"
                f"👉 回复【1】单次转存，回复【1+】转存并加入每日追更"
            )

        # Keyword search
        if not self.has_search_sources():
            return (
                "ℹ️ 当前尚未配置任何搜索源（为规避版权风险，本项目不内置默认源）。\n"
                "你可以：\n"
                "1️⃣ 直接转发夸克分享链接给我一键转存/追更；\n"
                "2️⃣ 在 Web 面板或环境变量配置自己的 PANSOU_URL / CUSTOM_SEARCH_URL / 搜索频道。"
            )
        try:
            items = self.search(text)
        except Exception as exc:
            return f"❌ 搜索失败：{exc}"

        if not items:
            return f"😕 没搜到「{text}」的可用夸克资源，试试换个简称再发一次。"

        with self._cache_lock:
            self._user_cache[user_key] = {"ts": time.time(), "keyword": text, "items": items}

        folder = sanitize_folder_name(text)
        lines = [f"🎬「{text}」找到 {len(items)} 个可用夸克资源："]
        for i, it in enumerate(items, 1):
            extra = f" · {it.item_count}项" if it.item_count else ""
            if it.preview:
                extra += f"（{it.preview}）"
            lines.append(f"{i}. {it.title}\n   📅 {it.date} · {it.channel}{extra}")
        lines.append(f"\n📂 保存目录：{self.settings.save_base_dir}/{folder}")
        lines.append("👉 回复数字【1】单次转存，回复【1+】转存并加入每日追更")
        return "\n".join(lines)
