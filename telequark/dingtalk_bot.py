"""Optional DingTalk Bot using official Stream mode (no public IP or webhook needed)."""

from __future__ import annotations

import asyncio
import logging

from .service import TeleQuarkService

logger = logging.getLogger("telequark.dingtalk")


def run_dingtalk_bot(service: TeleQuarkService) -> None:
    import dingtalk_stream
    from dingtalk_stream import AckMessage, CallbackMessage, ChatbotHandler, ChatbotMessage, Credential, DingTalkStreamClient

    allowed = service.settings.dingtalk_allowed_users

    class TeleQuarkDingTalkHandler(ChatbotHandler):
        async def process(self, callback: CallbackMessage) -> tuple[str, str]:
            try:
                incoming = ChatbotMessage.from_dict(callback.data)
                text = (incoming.text.content or "").strip() if incoming.text else ""
                sender_id = str(
                    getattr(incoming, "sender_staff_id", "")
                    or getattr(incoming, "sender_id", "")
                    or "default"
                )
                if allowed and sender_id not in allowed:
                    logger.info("Ignored unauthorized DingTalk user: %s", sender_id)
                    return AckMessage.STATUS_OK, "OK"
                if not text:
                    return AckMessage.STATUS_OK, "OK"

                reply = await asyncio.to_thread(
                    service.handle_plain_chat_command, f"dingtalk:{sender_id}", text
                )
                if reply:
                    self.reply_text(reply, incoming)
            except Exception as exc:
                logger.exception("DingTalk handler error: %s", exc)
            return AckMessage.STATUS_OK, "OK"

    credential = Credential(
        service.settings.dingtalk_client_id,
        service.settings.dingtalk_client_secret,
    )
    client = DingTalkStreamClient(credential)
    client.register_callback_handler(ChatbotMessage.TOPIC, TeleQuarkDingTalkHandler())
    logger.info("Starting DingTalk Stream long-connection bot...")
    client.start_forever()
