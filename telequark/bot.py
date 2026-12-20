"""Optional Telegram Bot interaction layer powered by TeleQuarkService."""

from __future__ import annotations

import html
import json
import logging
import threading
import time
import uuid
from typing import Any

import requests

from .discover import CATEGORIES, fetch_trending, resolve_category_from_text
from .quark_client import QuarkAuthError, QuarkClient, sanitize_folder_name
from .search import SearchResult
from .service import TeleQuarkService, format_save_summary

logger = logging.getLogger("telequark.bot")


class TeleQuarkBot:
    def __init__(self, service: TeleQuarkService) -> None:
        self.service = service
        self.settings = service.settings
        self.store = service.store
        self.api_base = f"{self.settings.tg_api_base}/bot{self.settings.tg_bot_token}"
        self.session = requests.Session()
        self.proxies = self.settings.requests_proxies
        self._cache: dict[str, dict[str, Any]] = {}
        self._cache_lock = threading.Lock()

    def _tg(self, method: str, payload: dict[str, Any] | None = None, timeout: int = 35) -> dict[str, Any]:
        resp = self.session.post(
            f"{self.api_base}/{method}",
            json=payload or {},
            proxies=self.proxies,
            timeout=timeout,
        )
        data = resp.json()
        if not data.get("ok"):
            logger.warning("Telegram API %s error: %s", method, data)
        return data

    def send_msg(
        self, chat_id: int, text: str, reply_markup: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "chat_id": chat_id,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        }
        if reply_markup:
            payload["reply_markup"] = reply_markup
        return self._tg("sendMessage", payload)

    def edit_msg(
        self,
        chat_id: int,
        msg_id: int,
        text: str,
        reply_markup: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "chat_id": chat_id,
            "message_id": msg_id,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        }
        if reply_markup:
            payload["reply_markup"] = reply_markup
        return self._tg("editMessageText", payload)

    def delete_msg(self, chat_id: int, msg_id: int) -> None:
        try:
            self._tg("deleteMessage", {"chat_id": chat_id, "message_id": msg_id}, timeout=10)
        except Exception:
            pass

    def answer_cb(self, cb_id: str, text: str = "") -> None:
        try:
            self._tg("answerCallbackQuery", {"callback_query_id": cb_id, "text": text}, timeout=10)
        except Exception:
            pass

    def _is_authorized(self, chat_id: int | None) -> bool:
        if chat_id is None:
            return False
        if not self.settings.tg_chat_ids:
            return True
        return chat_id in self.settings.tg_chat_ids

    def _prune_cache(self) -> None:
        now = time.time()
        with self._cache_lock:
            expired = [k for k, v in self._cache.items() if now - v["ts"] > 1800]
            for k in expired:
                del self._cache[k]

    def register_commands(self) -> None:
        commands = [
            {"command": "start", "description": "使用说明"},
            {"command": "hot", "description": "查看豆瓣热门综艺与影视推荐"},
            {"command": "tasks", "description": "查看/管理每日追更列表"},
            {"command": "run", "description": "立即运行全部追更任务"},
            {"command": "sign", "description": "夸克账号状态与每日签到"},
            {"command": "channels", "description": "查看搜索频道"},
            {"command": "status", "description": "运行状态与下次调度时间"},
        ]
        for attempt in range(3):
            try:
                res = self._tg("setMyCommands", {"commands": commands}, timeout=15)
                if res.get("ok"):
                    logger.info("Telegram bot menu commands registered.")
                    return
            except Exception as exc:
                logger.warning("register_commands attempt %d failed: %s", attempt + 1, exc)
                time.sleep(2)

    def _handle_search(self, chat_id: int, keyword: str) -> None:
        if not self.service.has_search_sources():
            self.send_msg(
                chat_id,
                "ℹ️ 当前尚未配置搜索源（本项目不内置默认版权资源源）。\n"
                "你可以直接转发夸克分享链接给我，或用 /addchannel 添加自己的频道，或在 Web 面板 / 环境变量配置 <code>PANSOU_URL</code> / <code>CUSTOM_SEARCH_URL</code>。",
            )
            return

        sent = self.send_msg(
            chat_id, f"🔍 正在搜索「<b>{html.escape(keyword)}</b>」的可用夸克资源..."
        )
        msg_id = sent.get("result", {}).get("message_id")
        try:
            items = self.service.search(keyword)
        except QuarkAuthError as exc:
            self.edit_msg(chat_id, msg_id, f"⚠️ {html.escape(str(exc))}")
            return
        except Exception as exc:
            logger.exception("Search failed for %s", keyword)
            self.edit_msg(chat_id, msg_id, f"❌ 搜索出错：{html.escape(str(exc))}")
            return

        if not items:
            self.edit_msg(
                chat_id,
                msg_id,
                f"😕 没搜到「<b>{html.escape(keyword)}</b>」的可用夸克资源。\n试试换个简称再发一次。",
            )
            return

        self._prune_cache()
        cid = uuid.uuid4().hex[:8]
        with self._cache_lock:
            self._cache[cid] = {"ts": time.time(), "keyword": keyword, "items": items}

        folder = sanitize_folder_name(keyword)
        lines = [f"🎬 <b>「{html.escape(keyword)}」</b> 找到 {len(items)} 个可用夸克资源（已优先排序合集）：\n"]
        buttons: list[list[dict[str, str]]] = []
        if len(items) >= 2:
            buttons.append(
                [
                    {"text": f"📦 合并存全部({len(items)}源)", "callback_data": f"all:{cid}"},
                    {"text": "📦 全部存并追更", "callback_data": f"allsub:{cid}"},
                ]
            )
        for idx, it in enumerate(items, 1):
            cnt = it.video_count or it.item_count
            if cnt >= 2:
                extra = f" · 🎬{cnt}集(合集)"
            elif cnt == 1:
                extra = " · 🎬1集(单期)"
            else:
                extra = ""
            if it.preview:
                extra += f"（{html.escape(it.preview)}）"
            lines.append(
                f"<b>{idx}.</b> {html.escape(it.title)}\n"
                f"    📅 {it.date} · {html.escape(it.channel)}{extra}"
            )
            buttons.append(
                [
                    {"text": f"{idx} ⚡存一次", "callback_data": f"once:{cid}:{idx-1}"},
                    {"text": f"{idx} 🔁加追更", "callback_data": f"sub:{cid}:{idx-1}"},
                ]
            )
        buttons.append([{"text": "❌ 取消", "callback_data": f"cancel:{cid}"}])
        lines.append(
            f"\n📂 保存目录：<code>{html.escape(self.settings.save_base_dir)}/{html.escape(folder)}</code>"
        )
        lines.append("💡 单链接可能只有最新期；点上方「📦 合并存全部」可自动去重收齐本季所有存活期数")
        self.edit_msg(chat_id, msg_id, "\n".join(lines), {"inline_keyboard": buttons})

    def _handle_direct_link(self, chat_id: int, raw_text: str) -> None:
        sent = self.send_msg(chat_id, "🔎 正在解析夸克分享链接...")
        msg_id = sent.get("result", {}).get("message_id")
        try:
            item = self.service.inspect_direct_link(raw_text)
        except QuarkAuthError as exc:
            self.edit_msg(chat_id, msg_id, f"⚠️ {html.escape(str(exc))}")
            return
        if not item:
            self.edit_msg(chat_id, msg_id, "❌ 这个夸克链接已失效或缺少提取码。")
            return

        cid = uuid.uuid4().hex[:8]
        with self._cache_lock:
            self._cache[cid] = {"ts": time.time(), "keyword": item.title, "items": [item]}

        kb = {
            "inline_keyboard": [
                [
                    {"text": "⚡ 存一次", "callback_data": f"once:{cid}:0"},
                    {"text": "🔁 加入每日追更", "callback_data": f"sub:{cid}:0"},
                ],
                [{"text": "❌ 取消", "callback_data": f"cancel:{cid}"}],
            ]
        }
        self.edit_msg(
            chat_id,
            msg_id,
            f"🔗 <b>已识别有效夸克链接</b>\n"
            f"📦 内容：{html.escape(item.preview or item.title)}（🎬{item.video_count or item.item_count}集）\n"
            f"📂 保存路径：<code>{html.escape(self.settings.save_base_dir)}/{html.escape(item.title)}</code>\n\n"
            f"请选择操作：",
            kb,
        )

    def _handle_tasks(self, chat_id: int) -> None:
        tasks = self.store.list_tasks()
        if not tasks:
            self.send_msg(chat_id, "📋 当前每日追更列表为空。\n直接发片名或夸克链接给我，点「🔁加追更」即可添加。")
            return
        lines = [
            f"📋 <b>每日追更列表（共 {len(tasks)} 个）</b>\n"
            f"⏰ 定时：<code>{html.escape(self.settings.cron_schedule)}</code>\n"
        ]
        buttons: list[list[dict[str, str]]] = []
        for idx, t in enumerate(tasks, 1):
            lines.append(
                f"<b>{idx}.</b> {html.escape(t.get('name', ''))}\n"
                f"    📂 <code>{html.escape(t.get('save_path', ''))}</code>"
            )
            row_btns: list[dict[str, str]] = []
            pending = t.get("pending_replacement") or {}
            cands = pending.get("candidates") or []
            if cands and pending.get("proposal_id"):
                lines.append(f"    ⚠️ 原链接已失效，已找到 {len(cands)} 个可用新源")
                row_btns.append(
                    {
                        "text": f"🔄 替换 {idx} 为新源1",
                        "callback_data": f"rep:{pending['proposal_id']}:0",
                    }
                )
            row_btns.append(
                {
                    "text": f"🗑 删除 {idx}. {str(t.get('name', ''))[:16]}",
                    "callback_data": f"deltask:{idx-1}",
                }
            )
            buttons.append(row_btns)
        self.send_msg(chat_id, "\n".join(lines), {"inline_keyboard": buttons})

    def _handle_channels(self, chat_id: int) -> None:
        channels = self.store.list_channels()
        lines = [f"📡 <b>当前搜索频道（共 {len(channels)} 个）</b>\n"]
        for i, c in enumerate(channels, 1):
            flag = "✅" if c.get("enabled", True) else "⏸"
            lines.append(
                f"{i}. {flag} {html.escape(str(c.get('name', '')))} (<code>{html.escape(str(c.get('id', '')))}</code>)"
            )
        lines.append("\n➕ 添加频道：<code>/addchannel 频道ID 显示名</code>")
        lines.append("➖ 删除频道：<code>/delchannel 频道ID</code>")
        self.send_msg(chat_id, "\n".join(lines))

    def _handle_sign(self, chat_id: int) -> None:
        try:
            quark = self.service.get_quark()
            acct = quark.check_account()
            _, sign_msg = quark.daily_sign()
            self.send_msg(
                chat_id,
                f"👤 <b>夸克账号状态</b>\n"
                f"• 昵称：{html.escape(str(acct['nickname']))} ({html.escape(str(acct['vip']))})\n"
                f"• 容量：{acct['used_gb']} GB / {acct['total_gb']} GB\n"
                f"• 签到：{html.escape(sign_msg)}",
            )
        except Exception as exc:
            self.send_msg(chat_id, f"❌ 检查账号失败：{html.escape(str(exc))}")

    def _handle_setcookie(self, chat_id: int, msg_id: int, raw_text: str) -> None:
        self.delete_msg(chat_id, msg_id)
        parts = raw_text.split(None, 1)
        if len(parts) < 2 or not parts[1].strip():
            self.send_msg(chat_id, "用法：<code>/setcookie 你的完整夸克Cookie</code>（发完自动删除原消息）")
            return
        new_cookie = parts[1].strip()
        if new_cookie.lower().startswith("cookie:"):
            new_cookie = new_cookie[7:].strip()
        try:
            acct = QuarkClient(new_cookie).check_account()
            self.store.set_cookie(new_cookie)
            self.send_msg(
                chat_id,
                f"✅ 夸克 Cookie 已更新并验证有效（已自动删除原消息）！\n"
                f"👤 当前账号：{html.escape(str(acct['nickname']))}",
            )
        except Exception as exc:
            self.send_msg(chat_id, f"❌ Cookie 验证失败，未保存：{html.escape(str(exc))}")

    def _handle_callback(self, cb: dict[str, Any]) -> None:
        cb_id = cb["id"]
        msg = cb.get("message", {})
        chat_id = msg.get("chat", {}).get("id")
        msg_id = msg.get("message_id")
        data = cb.get("data", "")

        if not self._is_authorized(chat_id):
            self.answer_cb(cb_id, "无权限")
            return

        if data.startswith("cancel:"):
            cid = data.split(":", 1)[1]
            with self._cache_lock:
                self._cache.pop(cid, None)
            self.answer_cb(cb_id, "已取消")
            self.edit_msg(chat_id, msg_id, "已取消本次操作。")
            return

        if data.startswith("deltask:"):
            idx = int(data.split(":", 1)[1])
            ok, name = self.store.remove_task(idx)
            self.answer_cb(cb_id, "已删除" if ok else "未找到")
            if ok:
                self.edit_msg(chat_id, msg_id, f"🗑 已从每日追更移除：<b>{html.escape(name)}</b>")
            else:
                self.edit_msg(chat_id, msg_id, "❌ 未找到该追更任务。")
            return

        if data.startswith("repno:"):
            proposal_id = data.split(":", 1)[1]
            ok, msg_txt = self.service.dismiss_task_replacement(proposal_id)
            self.answer_cb(cb_id, "已忽略" if ok else "操作失败")
            if ok:
                self.edit_msg(
                    chat_id,
                    msg_id,
                    f"👌 已暂不替换《<b>{html.escape(msg_txt)}</b>》的链接（保留原任务）。",
                )
            else:
                self.edit_msg(chat_id, msg_id, f"❌ {html.escape(msg_txt)}")
            return

        if data.startswith("rep:"):
            parts = data.split(":")
            if len(parts) != 3 or not parts[2].isdigit():
                self.answer_cb(cb_id, "参数无效")
                return
            _, proposal_id, idx_str = parts
            self.answer_cb(cb_id, "正在替换并同步...")
            self.edit_msg(chat_id, msg_id, "⏳ 正在替换追更链接并立即同步...")
            ok, msg_txt, summary = self.service.apply_task_replacement(
                proposal_id, int(idx_str), sync_now=True
            )
            if not ok:
                self.edit_msg(chat_id, msg_id, f"❌ {html.escape(msg_txt)}")
            elif summary is None:
                self.edit_msg(chat_id, msg_id, f"⚠️ {html.escape(msg_txt)}")
            else:
                icon = "✅" if not summary.errors else "⚠️"
                body = format_save_summary(summary)
                self.edit_msg(
                    chat_id,
                    msg_id,
                    f"{icon} <b>{html.escape(msg_txt)}</b>\n"
                    f"📂 目录：<code>{html.escape(summary.save_path)}</code>\n"
                    f"📺 去 NAS 影视墙刷新即可观看\n\n"
                    f"<pre>{html.escape(body)}</pre>",
                )
            return

        if data.startswith("all:") or data.startswith("allsub:"):
            mode, cid = data.split(":", 1)
            with self._cache_lock:
                entry = self._cache.get(cid)
            if not entry or not entry.get("items"):
                self.answer_cb(cb_id, "搜索结果已过期，请重新发片名")
                return
            items_all: list[SearchResult] = entry["items"]
            subscribe = mode == "allsub"
            action_label = (
                f"合并转存全部 {len(items_all)} 源并加入追更"
                if subscribe
                else f"合并转存全部 {len(items_all)} 源"
            )
            folder = sanitize_folder_name(entry["keyword"])
            preview_path = f"{self.settings.save_base_dir}/{folder}"
            self.answer_cb(cb_id, "正在合并转存...")
            self.edit_msg(
                chat_id,
                msg_id,
                f"⏳ 正在执行 <b>{action_label}</b>...\n"
                f"📂 <code>{html.escape(preview_path)}</code>",
            )
            try:
                save_path, summary, sub_msg = self.service.save_batch_or_subscribe(
                    entry["keyword"],
                    [it.share_url for it in items_all],
                    subscribe=subscribe,
                )
                sub_note = (
                    f"\n🔁 {sub_msg}（定时：<code>{html.escape(self.settings.cron_schedule)}</code>）"
                    if subscribe
                    else ""
                )
                body = format_save_summary(summary)
                icon = "✅" if not summary.errors else "⚠️"
                self.edit_msg(
                    chat_id,
                    msg_id,
                    f"{icon} <b>{action_label}完成！</b>\n"
                    f"📂 目录：<code>{html.escape(save_path)}</code>{sub_note}\n"
                    f"📺 去 NAS 影视墙刷新即可观看\n\n"
                    f"<pre>{html.escape(body)}</pre>",
                )
            except QuarkAuthError as exc:
                self.edit_msg(chat_id, msg_id, f"⚠️ {html.escape(str(exc))}")
            except Exception as exc:
                logger.exception("Batch save failed for %s", entry["keyword"])
                self.edit_msg(chat_id, msg_id, f"❌ 合并转存出错：{html.escape(str(exc))}")
            return

        if data.startswith("once:") or data.startswith("sub:"):
            mode, cid, idx_str = data.split(":")
            idx = int(idx_str)
            with self._cache_lock:
                entry = self._cache.get(cid)
            if not entry or idx >= len(entry["items"]):
                self.answer_cb(cb_id, "搜索结果已过期，请重新发片名")
                return
            item: SearchResult = entry["items"][idx]
            subscribe = mode == "sub"
            action_label = "转存并加入每日追更" if subscribe else "单次转存"
            folder = sanitize_folder_name(entry["keyword"])
            preview_path = f"{self.settings.save_base_dir}/{folder}"

            self.answer_cb(cb_id, "开始处理...")
            self.edit_msg(
                chat_id,
                msg_id,
                f"⏳ 正在执行 <b>{action_label}</b>...\n"
                f"🎬 {html.escape(item.title)}\n"
                f"📂 <code>{html.escape(preview_path)}</code>",
            )

            try:
                save_path, summary, sub_msg = self.service.save_or_subscribe(
                    entry["keyword"], item.share_url, subscribe=subscribe
                )
                sub_note = f"\n🔁 {sub_msg}（定时：<code>{html.escape(self.settings.cron_schedule)}</code>）" if subscribe else ""
                body = format_save_summary(summary)
                icon = "✅" if not summary.errors else "⚠️"
                self.edit_msg(
                    chat_id,
                    msg_id,
                    f"{icon} <b>{action_label}完成！</b>\n"
                    f"📂 目录：<code>{html.escape(save_path)}</code>{sub_note}\n"
                    f"📺 去 NAS 影视墙刷新即可观看\n\n"
                    f"<pre>{html.escape(body)}</pre>",
                )
            except QuarkAuthError as exc:
                self.edit_msg(chat_id, msg_id, f"⚠️ {html.escape(str(exc))}")
            except Exception as exc:
                logger.exception("Save failed for %s", item.share_url)
                self.edit_msg(chat_id, msg_id, f"❌ 转存出错：{html.escape(str(exc))}")

    def _handle_message(self, msg: dict[str, Any]) -> None:
        chat_id = msg.get("chat", {}).get("id")
        msg_id = msg.get("message_id")
        if not self._is_authorized(chat_id):
            logger.info("Ignored unauthorized chat_id=%s", chat_id)
            return
        text = (msg.get("text") or "").strip()
        if not text:
            return

        if text.startswith("/start") or text.startswith("/help"):
            self.send_msg(
                chat_id,
                "🎬 <b>TeleQuark 夸克追剧助手已就绪</b>\n\n"
                "<b>极简用法：</b>\n"
                "1️⃣ <b>直接发片名/综艺名</b>（如 <code>现在就出发 4</code>）→ 搜可用夸克资源，点「⚡存一次」或「🔁加追更」\n"
                "2️⃣ <b>直接转发夸克分享链接</b> → 同样一键转存或加追更\n\n"
                "<b>常用命令：</b>\n"
                "• /hot — 查看豆瓣热门综艺/电影/国产剧推荐\n"
                "• /tasks — 查看或删除每日追更\n"
                "• /run — 立即运行全部追更任务\n"
                "• /sign — 查看夸克容量并每日签到\n"
                "• /channels — 管理搜索频道\n"
                "• /setcookie &lt;Cookie&gt; — 远程更新夸克 Cookie\n"
                "• /status — 查看运行状态\n\n"
                f"📂 默认保存目录：<code>{html.escape(self.settings.save_base_dir)}/片名</code>",
            )
        elif text.startswith("/hot"):
            arg = text[4:].strip()
            cat_key = resolve_category_from_text(arg)
            cat_label = CATEGORIES[cat_key]["label"]
            items = fetch_trending(cat_key, limit=10)
            if not items:
                self.send_msg(chat_id, f"😕 暂时拉取不到「{html.escape(cat_label)}」榜单，请稍后再试。")
            else:
                lines = [f"🔥 <b>豆瓣【{html.escape(cat_label)}】Top 10</b>\n"]
                for i, it in enumerate(items, 1):
                    rate = f" ⭐{html.escape(it['rate'])}" if it.get("rate") else ""
                    lines.append(f"{i}. <code>{html.escape(it['title'])}</code>{rate}")
                lines.append("\n💡 点击复制任意片名发给我即可搜索资源；支持 <code>/hot 电影</code>、<code>/hot 国产剧</code>、<code>/hot 动漫</code>")
                self.send_msg(chat_id, "\n".join(lines))
        elif text.startswith("/tasks"):
            self._handle_tasks(chat_id)
        elif text.startswith("/run"):
            sent = self.send_msg(chat_id, "⏳ 正在执行全部每日追更任务...")
            rid = sent.get("result", {}).get("message_id")
            report = self.service.run_scheduled_sync(manual=True)
            self.edit_msg(chat_id, rid, f"<b>追更执行结果</b>\n<pre>{html.escape(report)}</pre>")
            for ev in self.service.last_expired_events:
                tg_html, kb = self.service.build_replacement_tg_message(ev)
                self.send_msg(chat_id, tg_html, kb)
        elif text.startswith("/sign"):
            self._handle_sign(chat_id)
        elif text.startswith("/channels"):
            self._handle_channels(chat_id)
        elif text.startswith("/addchannel"):
            parts = text.split(None, 2)
            if len(parts) < 2:
                self.send_msg(chat_id, "用法：<code>/addchannel 频道ID 显示名</code>")
            else:
                _, msg_txt = self.store.add_channel(parts[1], parts[2] if len(parts) > 2 else parts[1])
                self.send_msg(chat_id, f"📡 {html.escape(msg_txt)}")
        elif text.startswith("/delchannel"):
            parts = text.split(None, 1)
            if len(parts) < 2:
                self.send_msg(chat_id, "用法：<code>/delchannel 频道ID</code>")
            else:
                _, msg_txt = self.store.remove_channel(parts[1])
                self.send_msg(chat_id, f"📡 {html.escape(msg_txt)}")
        elif text.startswith("/setcookie"):
            self._handle_setcookie(chat_id, msg_id, text)
        elif text.startswith("/status"):
            st = self.service.get_status_dict()
            self.send_msg(
                chat_id,
                f"📊 <b>TeleQuark 运行状态</b>\n"
                f"• 保存根目录：<code>{html.escape(st['save_base_dir'])}</code>\n"
                f"• 追更任务数：{st['task_count']}\n"
                f"• 启用频道数：{st['channel_count']}\n"
                f"• 定时规则：<code>{html.escape(st['cron_schedule'])}</code>\n"
                f"• 下次自动运行：{html.escape(st['next_run'])}\n"
                f"• PanSou 源：{'已配置' if st['pansou_url'] else '未配置'}\n"
                f"• 自定义源：{'已配置' if st['custom_search_url'] else '未配置'}\n"
                f"• Bark 推送：{'已配置' if st['bark_configured'] else '未配置'}",
            )
        elif "pan.quark.cn/s/" in text:
            self._handle_direct_link(chat_id, text)
        elif text.startswith("/"):
            self.send_msg(chat_id, "未知命令，直接发片名即可搜索，或发 /start 查看帮助。")
        else:
            self._handle_search(chat_id, text)

    def run_forever(self) -> None:
        self.register_commands()
        offset = 0
        logger.info("Starting Telegram long-polling loop...")
        while True:
            try:
                resp = self.session.get(
                    f"{self.api_base}/getUpdates",
                    params={
                        "timeout": 25,
                        "offset": offset,
                        "allowed_updates": json.dumps(["message", "callback_query"]),
                    },
                    proxies=self.proxies,
                    timeout=35,
                )
                data = resp.json()
                if not data.get("ok"):
                    logger.warning("getUpdates returned error: %s", data)
                    time.sleep(3)
                    continue
                for upd in data.get("result", []):
                    offset = upd["update_id"] + 1
                    if "message" in upd:
                        threading.Thread(
                            target=self._handle_message, args=(upd["message"],), daemon=True
                        ).start()
                    elif "callback_query" in upd:
                        threading.Thread(
                            target=self._handle_callback, args=(upd["callback_query"],), daemon=True
                        ).start()
            except Exception as exc:
                logger.warning("Polling error: %s", exc)
                time.sleep(3)
