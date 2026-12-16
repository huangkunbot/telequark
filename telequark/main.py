"""Main entrypoint: initializes config, APScheduler cron job, and Telegram bot."""

from __future__ import annotations

import html
import logging
import socket
import sys
import time

import urllib3.util.connection as urllib3_cn
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from .bot import TeleQuarkBot
from .config import Settings, StateStore
from .notify import Notifier
from .quark_client import QuarkAuthError, QuarkClient

logging.basicConfig(
    level=logging.INFO,
    format="[%(asctime)s] [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("telequark.main")


def run_scheduled_sync(
    settings: Settings,
    store: StateStore,
    notifier: Notifier,
    *,
    manual: bool = False,
) -> str:
    """Execute daily Quark sign-in and all subscribed auto-follow tasks."""
    cookie = store.get_cookie(settings.quark_cookie)
    if not cookie:
        msg = "⚠️ 未配置夸克 Cookie，请发送 /setcookie 设置。"
        if not manual:
            notifier.send_all("TeleQuark 提醒", msg)
        return msg

    quark = QuarkClient(cookie)
    today = time.strftime("%Y-%m-%d")
    sign_note = ""

    try:
        quark.check_account()
        if store.get_last_sign_date() != today:
            ok, smsg = quark.daily_sign()
            if ok:
                store.set_last_sign_date(today)
            sign_note = f"📅 夸克签到：{smsg}"
    except QuarkAuthError as exc:
        alert = f"⚠️ {exc}"
        notifier.send_all("TeleQuark Cookie 失效提醒", str(exc), tg_html=f"<b>{html.escape(alert)}</b>")
        return alert
    except Exception as exc:
        logger.exception("Account check failed")
        return f"❌ 检查夸克账号异常：{html.escape(str(exc))}"

    tasks = [t for t in store.list_tasks() if t.get("enabled", True)]
    if not tasks:
        base = "📋 当前没有启用的追更任务。"
        return f"{sign_note}\n{base}".strip()

    updated_blocks: list[str] = []
    error_blocks: list[str] = []
    total_saved = 0

    for t in tasks:
        name = str(t.get("name", "未命名"))
        share_url = str(t.get("share_url", ""))
        save_path = str(t.get("save_path", f"{settings.save_base_dir}/{name}"))
        try:
            summary = quark.save_share_recursive(
                share_url,
                save_path,
                exclude_keywords=settings.exclude_keywords,
                exclude_extensions=settings.exclude_extensions,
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
            notifier.send_all("TeleQuark Cookie 失效提醒", str(exc))
            return f"⚠️ {html.escape(str(exc))}"
        except Exception as exc:
            logger.exception("Task %s failed", name)
            error_blocks.append(f"• 《{name}》异常：{exc}")

    plain_lines = []
    if sign_note:
        plain_lines.append(sign_note)
    if updated_blocks:
        plain_lines.append(f"✅ 本次共转存 {total_saved} 个新文件：")
        plain_lines.extend(updated_blocks)
    else:
        plain_lines.append(f"ℹ️ 已检查 {len(tasks)} 个追更任务，暂无新更新。")
    if error_blocks:
        plain_lines.append("⚠️ 异常任务：")
        plain_lines.extend(error_blocks)

    plain_report = "\n".join(plain_lines)

    if not manual and (updated_blocks or error_blocks or settings.notify_on_no_update):
        title = f"TeleQuark 更新了 {total_saved} 个文件" if updated_blocks else "TeleQuark 追更提醒"
        notifier.send_all(title, plain_report, tg_html=f"<b>{html.escape(title)}</b>\n<pre>{html.escape(plain_report)}</pre>")

    return f"<b>追更执行结果</b>\n<pre>{html.escape(plain_report)}</pre>"


def main() -> None:
    settings = Settings.from_env()
    if settings.force_ipv4:
        urllib3_cn.allowed_gai_family = lambda: socket.AF_INET
        logger.info("IPv4-only DNS mode enabled (FORCE_IPV4=true).")

    if not settings.tg_bot_token:
        logger.error("TG_BOT_TOKEN is required. Set it in .env or docker-compose.yml.")
        sys.exit(1)

    store = StateStore(settings.data_dir, initial_cookie=settings.quark_cookie)
    notifier = Notifier(
        bark_url=settings.bark_url,
        tg_bot_token=settings.tg_bot_token,
        tg_chat_ids=settings.tg_chat_ids,
        tg_api_base=settings.tg_api_base,
        proxies=settings.requests_proxies,
    )

    scheduler = BackgroundScheduler(timezone=settings.tz)
    trigger = CronTrigger.from_crontab(settings.cron_schedule, timezone=settings.tz)
    job = scheduler.add_job(
        lambda: run_scheduled_sync(settings, store, notifier, manual=False),
        trigger=trigger,
        id="auto_follow",
        replace_existing=True,
    )
    scheduler.start()
    logger.info("Scheduler started with cron '%s' (%s).", settings.cron_schedule, settings.tz)

    def get_next_run() -> str:
        nrt = job.next_run_time
        return nrt.strftime("%Y-%m-%d %H:%M:%S") if nrt else "未调度"

    bot = TeleQuarkBot(
        settings=settings,
        store=store,
        notifier=notifier,
        run_all_callback=lambda manual: run_scheduled_sync(settings, store, notifier, manual=manual),
        next_run_getter=get_next_run,
    )
    bot.run_forever()


if __name__ == "__main__":
    main()
