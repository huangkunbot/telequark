"""Main entrypoint: launches APScheduler, built-in Web UI, and any enabled bots (Feishu / DingTalk / Telegram)."""

from __future__ import annotations

import logging
import socket
import sys
import threading
import time

import urllib3.util.connection as urllib3_cn
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from . import __version__
from .bot import TeleQuarkBot
from .config import Settings, StateStore
from .notify import Notifier
from .service import TeleQuarkService

logging.basicConfig(
    level=logging.INFO,
    format="[%(asctime)s] [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("telequark.main")


def _spawn_daemon(name: str, target) -> threading.Thread:
    def _runner() -> None:
        while True:
            try:
                target()
                return
            except Exception as exc:
                logger.exception("Service %s crashed, restarting in 5s: %s", name, exc)
                time.sleep(5)

    t = threading.Thread(target=_runner, name=name, daemon=True)
    t.start()
    return t


def main() -> None:
    settings = Settings.from_env()
    logger.info("Booting TeleQuark v%s...", __version__)

    if settings.force_ipv4:
        urllib3_cn.allowed_gai_family = lambda: socket.AF_INET
        logger.info("IPv4-only DNS mode enabled (FORCE_IPV4=true).")

    store = StateStore(
        settings.data_dir,
        initial_cookie=settings.quark_cookie,
        admin_user=settings.web_admin_user,
        admin_password=settings.web_password,
    )
    notifier = Notifier(
        bark_url=settings.bark_url,
        feishu_webhook_url=settings.feishu_webhook_url,
        dingtalk_webhook_url=settings.dingtalk_webhook_url,
        tg_bot_token=settings.tg_bot_token,
        tg_chat_ids=settings.tg_chat_ids,
        tg_api_base=settings.tg_api_base,
        proxies=settings.requests_proxies,
    )

    job_ref: dict[str, object] = {}

    def get_next_run() -> str:
        job = job_ref.get("job")
        nrt = getattr(job, "next_run_time", None) if job else None
        return nrt.strftime("%Y-%m-%d %H:%M:%S") if nrt else "未调度"

    service = TeleQuarkService(
        settings=settings,
        store=store,
        notifier=notifier,
        next_run_getter=get_next_run,
    )

    scheduler = BackgroundScheduler(
        timezone=settings.tz,
        job_defaults={"coalesce": True, "max_instances": 1, "misfire_grace_time": 300},
    )
    trigger = CronTrigger.from_crontab(settings.cron_schedule, timezone=settings.tz)
    job_ref["job"] = scheduler.add_job(
        lambda: service.run_scheduled_sync(manual=False),
        trigger=trigger,
        id="auto_follow",
        replace_existing=True,
        coalesce=True,
        max_instances=1,
        misfire_grace_time=300,
    )
    scheduler.start()
    logger.info(
        "Scheduler started with cron '%s' (%s, misfire_grace_time=300s).",
        settings.cron_schedule,
        settings.tz,
    )

    started: list[str] = []

    if settings.web_enabled:
        from .web import run_web_server

        _spawn_daemon("web-ui", lambda: run_web_server(service))
        started.append(f"WebUI(:{settings.web_port})")

    if settings.tg_bot_token:
        tg_bot = TeleQuarkBot(service)
        _spawn_daemon("telegram-bot", tg_bot.run_forever)
        started.append("TelegramBot")

    if settings.feishu_app_id and settings.feishu_app_secret:
        from .feishu_bot import run_feishu_bot

        _spawn_daemon("feishu-bot", lambda: run_feishu_bot(service))
        started.append("FeishuBot(WS)")

    if settings.dingtalk_client_id and settings.dingtalk_client_secret:
        from .dingtalk_bot import run_dingtalk_bot

        _spawn_daemon("dingtalk-bot", lambda: run_dingtalk_bot(service))
        started.append("DingTalkBot(Stream)")

    if not started:
        logger.error(
            "No interactive interface enabled! Enable WEB_ENABLED=true or configure at least one bot (Feishu / DingTalk / Telegram)."
        )
        sys.exit(1)

    logger.info("TeleQuark active interfaces: %s", ", ".join(started))
    try:
        while True:
            time.sleep(60)
    except KeyboardInterrupt:
        logger.info("Shutting down TeleQuark...")
        scheduler.shutdown(wait=False)


if __name__ == "__main__":
    main()
