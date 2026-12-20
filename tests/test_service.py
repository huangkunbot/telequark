"""Unit tests for TeleQuarkService conversational router (Feishu / DingTalk) and custom search."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, patch

from telequark.config import Settings, StateStore
from telequark.notify import Notifier
from telequark.quark_client import SaveSummary
from telequark.search import SearchResult, search_custom_api
from telequark.service import TeleQuarkService


def _make_settings(data_dir: Path) -> Settings:
    return Settings(
        quark_cookie="fake=1",
        data_dir=data_dir,
        save_base_dir="/夸克转存",
        cron_schedule="0 8,18,20 * * *",
        tz="Asia/Shanghai",
        exclude_keywords=["花絮"],
        exclude_extensions=[".jpg"],
        max_search_results=6,
        notify_on_no_update=False,
        web_enabled=True,
        web_host="0.0.0.0",
        web_port=5080,
        web_admin_user="admin",
        web_password="secret",
        pansou_url="",
        custom_search_url="",
        tg_channel_base="https://telegram.me/s",
        proxy_url="",
        force_ipv4=True,
        tg_bot_token="",
        tg_chat_ids=set(),
        tg_api_base="https://api.telegram.org",
        feishu_app_id="",
        feishu_app_secret="",
        feishu_allowed_users=set(),
        feishu_webhook_url="",
        dingtalk_client_id="",
        dingtalk_client_secret="",
        dingtalk_allowed_users=set(),
        dingtalk_webhook_url="",
        bark_url="",
    )


class TestServiceAndCustomSearch(unittest.TestCase):
    def test_no_search_sources_gives_helpful_byo_message(self) -> None:
        with TemporaryDirectory() as td:
            settings = _make_settings(Path(td))
            store = StateStore(Path(td), initial_cookie="fake=1")
            svc = TeleQuarkService(settings, store, Notifier())
            reply = svc.handle_plain_chat_command("feishu:u1", "现在就出发")
            self.assertIn("尚未配置任何搜索源", reply)
            self.assertIn("夸克分享链接", reply)

    def test_chat_search_and_selection_flow(self) -> None:
        with TemporaryDirectory() as td:
            settings = _make_settings(Path(td))
            store = StateStore(Path(td), initial_cookie="fake=1")
            store.set_search_urls(pansou_url="http://127.0.0.1:8888")
            svc = TeleQuarkService(settings, store, Notifier())

            fake_items = [
                SearchResult(
                    pwd_id="p1",
                    share_url="https://pan.quark.cn/s/p1",
                    title="现在就出发 第四季 4K",
                    date="2026-12-16",
                    channel="PanSou",
                    relevance=5,
                    item_count=4,
                    preview="EP01.mp4",
                )
            ]
            fake_summary = SaveSummary(
                save_path="/夸克转存/现在就出发 4",
                saved_files=["EP01.mp4", "EP02.mp4"],
            )
            with (
                patch.object(svc, "search", return_value=fake_items),
                patch.object(
                    svc,
                    "save_or_subscribe",
                    return_value=("/夸克转存/现在就出发 4", fake_summary, "已加入每日追更列表"),
                ) as mock_save,
            ):
                r1 = svc.handle_plain_chat_command("dingtalk:u1", "现在就出发 4")
                self.assertIn("1. 现在就出发 第四季 4K", r1)
                self.assertIn("回复数字【1】", r1)

                r2 = svc.handle_plain_chat_command("dingtalk:u1", "1+")
                self.assertIn("转存并加入每日追更完成", r2)
                self.assertIn("EP01.mp4", r2)
                mock_save.assert_called_once_with(
                    "现在就出发 4", "https://pan.quark.cn/s/p1", subscribe=True
                )

    def test_custom_search_api_placeholder(self) -> None:
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = [
            {
                "title": "大侦探 第十季 4K",
                "url": "https://pan.quark.cn/s/detective99",
                "pwd": "1234",
                "date": "2026-12-16",
            },
            {
                "title": "无关视频",
                "url": "https://pan.quark.cn/s/noise00",
                "date": "2026-12-16",
            },
        ]
        with patch("telequark.search.requests.get", return_value=mock_resp) as mock_get:
            res = search_custom_api("http://my-api/search?q={keyword}", "大侦探")
        self.assertEqual(len(res), 1)
        self.assertEqual(res[0].share_url, "https://pan.quark.cn/s/detective99?pwd=1234")
        called_url = mock_get.call_args[0][0]
        self.assertIn("http://my-api/search?q=", called_url)

    def test_expired_share_triggers_search_notify_and_replace_flow(self) -> None:
        with TemporaryDirectory() as td:
            settings = _make_settings(Path(td))
            store = StateStore(Path(td), initial_cookie="fake=1")
            store.set_search_urls(pansou_url="http://127.0.0.1:8888")
            store.set_last_sign_date("2099-01-01")
            store.add_task(
                "现在就出发第4季",
                "https://pan.quark.cn/s/dead111",
                "/夸克转存/现在就出发第4季",
            )

            notifier = Notifier(
                bark_url="https://api.day.app/testkey",
                tg_bot_token="123:abc",
                tg_chat_ids={999},
            )
            svc = TeleQuarkService(settings, store, notifier)

            expired_summary = SaveSummary(
                save_path="/夸克转存/现在就出发第4季",
                errors=["分享链接已失效或需要提取码"],
                share_expired=True,
            )
            synced_new_summary = SaveSummary(
                save_path="/夸克转存/现在就出发第4季",
                saved_files=["EP05.mp4"],
            )
            search_candidates = [
                SearchResult(
                    pwd_id="dead111",
                    share_url="https://pan.quark.cn/s/dead111",
                    title="旧失效链接",
                    date="2026-12-10",
                    channel="PanSou",
                ),
                SearchResult(
                    pwd_id="alive222",
                    share_url="https://pan.quark.cn/s/alive222",
                    title="现在就出发 第四季 4K 更新版",
                    date="2026-12-18",
                    channel="PanSou",
                    item_count=5,
                    preview="EP05.mp4",
                ),
            ]

            mock_quark = MagicMock()
            mock_quark.check_account.return_value = {"nickname": "test"}
            mock_quark.daily_sign.return_value = (True, "已签到")
            mock_quark.save_share_recursive.side_effect = [expired_summary, synced_new_summary]

            with (
                patch("telequark.service.QuarkClient", return_value=mock_quark),
                patch.object(svc, "search", return_value=search_candidates),
                patch.object(notifier, "send_bark") as mock_bark,
                patch.object(notifier, "send_telegram") as mock_tg,
            ):
                report = svc.run_scheduled_sync(manual=False)

                self.assertIn("已找到 1 个可用新源", report)
                self.assertIn("https://pan.quark.cn/s/alive222", report)
                self.assertNotIn("https://pan.quark.cn/s/dead111", report)

                tasks = store.list_tasks()
                pending = tasks[0].get("pending_replacement")
                self.assertIsNotNone(pending)
                proposal_id = pending["proposal_id"]
                self.assertEqual(len(pending["candidates"]), 1)
                self.assertEqual(
                    pending["candidates"][0]["share_url"], "https://pan.quark.cn/s/alive222"
                )

                mock_bark.assert_called_once()
                bark_title, bark_body = mock_bark.call_args[0][:2]
                self.assertIn("链接失效", bark_title)
                self.assertIn("https://pan.quark.cn/s/alive222", bark_body)
                self.assertIn("是否需要替换", bark_body)

                mock_tg.assert_called_once()
                tg_text = mock_tg.call_args[0][0]
                tg_markup = mock_tg.call_args[1]["reply_markup"]
                self.assertIn("https://pan.quark.cn/s/alive222", tg_text)
                cb_datas = [btn["callback_data"] for row in tg_markup["inline_keyboard"] for btn in row]
                self.assertIn(f"rep:{proposal_id}:0", cb_datas)
                self.assertIn(f"repno:{proposal_id}", cb_datas)

                # Confirm replacement via /replace 1 1 and sync immediately
                rep_reply = svc.handle_plain_chat_command("feishu:u1", "/replace 1 1")
                self.assertIn("已替换", rep_reply)
                self.assertIn("EP05.mp4", rep_reply)
                updated_task = store.list_tasks()[0]
                self.assertEqual(updated_task["share_url"], "https://pan.quark.cn/s/alive222")
                self.assertNotIn("pending_replacement", updated_task)

                # Verify /replace 1 0 dismisses a pending replacement
                store.set_task_pending_replacement(
                    updated_task["id"],
                    updated_task["share_url"],
                    [{"title": "另一个新源", "share_url": "https://pan.quark.cn/s/alive333"}],
                )
                dismiss_reply = svc.handle_plain_chat_command("feishu:u1", "/replace 1 0")
                self.assertIn("已忽略", dismiss_reply)
                self.assertNotIn("pending_replacement", store.list_tasks()[0])

    def test_batch_save_all_and_subscribe_via_chat(self) -> None:
        with TemporaryDirectory() as td:
            settings = _make_settings(Path(td))
            store = StateStore(Path(td), initial_cookie="fake=1")
            store.set_search_urls(pansou_url="http://127.0.0.1:8888")
            svc = TeleQuarkService(settings, store, Notifier())

            fake_items = [
                SearchResult(
                    pwd_id="pack2",
                    share_url="https://pan.quark.cn/s/pack2",
                    title="喜人奇妙夜 合集",
                    date="2026-12-19",
                    channel="CH1",
                    relevance=4,
                    item_count=1,
                    video_count=2,
                    preview="第01期上.mp4",
                ),
                SearchResult(
                    pwd_id="single1",
                    share_url="https://pan.quark.cn/s/single1",
                    title="喜人奇妙夜 最新",
                    date="2026-12-20",
                    channel="CH2",
                    relevance=4,
                    item_count=1,
                    video_count=1,
                    preview="第02期下.mkv",
                ),
            ]
            mock_quark = MagicMock()
            mock_quark.save_share_recursive.side_effect = [
                SaveSummary(save_path="/夸克转存/喜人奇妙夜", saved_files=["第01期上.mp4", "第01期下.mp4"]),
                SaveSummary(
                    save_path="/夸克转存/喜人奇妙夜",
                    saved_files=["第01期下.mp4", "第02期下.mkv"],
                    skipped_existing=1,
                ),
            ]
            with (
                patch.object(svc, "search", return_value=fake_items),
                patch.object(svc, "get_quark", return_value=mock_quark),
            ):
                r1 = svc.handle_plain_chat_command("feishu:u1", "喜人奇妙夜")
                self.assertIn("🎬2集(合集)", r1)
                self.assertIn("回复【all】合并存全部", r1)

                r2 = svc.handle_plain_chat_command("feishu:u1", "all+")
                self.assertIn("合并转存全部 2 源并加入每日追更完成", r2)
                self.assertIn("新增转存 3 个文件", r2)
                self.assertIn("第01期上.mp4", r2)
                self.assertIn("第02期下.mkv", r2)
                tasks = store.list_tasks()
                self.assertEqual(len(tasks), 1)
                self.assertEqual(tasks[0]["share_url"], "https://pan.quark.cn/s/pack2")


if __name__ == "__main__":
    unittest.main()
