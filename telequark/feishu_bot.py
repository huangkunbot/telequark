"""Optional Feishu (Lark) Bot using official WebSocket long-connection mode (no public IP needed)."""

from __future__ import annotations

import json
import logging
import re
import threading
from collections import deque

from .service import TeleQuarkService

logger = logging.getLogger("telequark.feishu")


def run_feishu_bot(service: TeleQuarkService) -> None:
    import lark_oapi as lark
    from lark_oapi.api.im.v1 import (
        P2ImMessageReceiveV1,
        ReplyMessageRequest,
        ReplyMessageRequestBody,
    )

    app_id = service.settings.feishu_app_id
    app_secret = service.settings.feishu_app_secret
    allowed = service.settings.feishu_allowed_users

    client = lark.Client.builder().app_id(app_id).app_secret(app_secret).build()
    seen_ids: deque[str] = deque(maxlen=200)
    seen_lock = threading.Lock()

    def reply_text(message_id: str, text: str) -> None:
        if not text:
            return
        req = (
            ReplyMessageRequest.builder()
            .message_id(message_id)
            .request_body(
                ReplyMessageRequestBody.builder()
                .msg_type("text")
                .content(json.dumps({"text": text}, ensure_ascii=False))
                .build()
            )
            .build()
        )
        resp = client.im.v1.message.reply(req)
        if not resp.success():
            logger.warning("Feishu reply failed: code=%s msg=%s", resp.code, resp.msg)

    def handle_async(user_id: str, message_id: str, text: str) -> None:
        try:
            reply = service.handle_plain_chat_command(f"feishu:{user_id}", text)
            if reply:
                reply_text(message_id, reply)
        except Exception as exc:
            logger.exception("Feishu handler error")
            reply_text(message_id, f"❌ 处理失败：{exc}")

    def on_message(data: P2ImMessageReceiveV1) -> None:
        try:
            event = data.event
            msg = event.message
            if not msg or msg.message_type != "text":
                return
            msg_id = str(msg.message_id or "")
            with seen_lock:
                if msg_id in seen_ids:
                    return
                seen_ids.append(msg_id)

            sender_id = ""
            if event.sender and event.sender.sender_id:
                sender_id = str(event.sender.sender_id.open_id or event.sender.sender_id.user_id or "")

            if allowed and sender_id not in allowed:
                logger.info("Ignored unauthorized Feishu user: %s", sender_id)
                return

            content = json.loads(msg.content or "{}")
            text = str(content.get("text", ""))
            # Strip group @mentions such as @_user_1
            text = re.sub(r"@_user_\d+\s*", "", text).strip()
            if not text:
                return

            threading.Thread(
                target=handle_async, args=(sender_id or "default", msg_id, text), daemon=True
            ).start()
        except Exception as exc:
            logger.warning("Feishu event parse error: %s", exc)

    event_handler = (
        lark.EventDispatcherHandler.builder("", "")
        .register_p2_im_message_receive_v1(on_message)
        .build()
    )
    ws_client = lark.ws.Client(
        app_id,
        app_secret,
        event_handler=event_handler,
        log_level=lark.LogLevel.INFO,
    )
    logger.info("Starting Feishu WebSocket long-connection bot...")
    ws_client.start()
