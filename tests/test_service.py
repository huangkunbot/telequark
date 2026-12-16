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


if __name__ == "__main__":
    unittest.main()
