"""Unit tests for QuarkClient helpers and recursive save."""

import unittest
from unittest.mock import patch

from telequark.quark_client import (
    QuarkClient,
    ShareInfo,
    extract_share_url,
    sanitize_folder_name,
    should_exclude_file,
)


class TestQuarkHelpers(unittest.TestCase):
    def test_extract_share_url(self) -> None:
        pwd_id, passcode, pdir = extract_share_url("https://pan.quark.cn/s/d559a2d773f0")
        self.assertEqual((pwd_id, passcode, pdir), ("d559a2d773f0", "", "0"))

        pwd_id, passcode, pdir = extract_share_url(
            "https://pan.quark.cn/s/abc12345?pwd=9k2a#/list/share/7e25ddd87cf64443b637125478733295-test"
        )
        self.assertEqual(pwd_id, "abc12345")
        self.assertEqual(passcode, "9k2a")
        self.assertEqual(pdir, "7e25ddd87cf64443b637125478733295")

    def test_sanitize_folder_name(self) -> None:
        self.assertEqual(sanitize_folder_name("  现在就出发/第4季:2026*  "), "现在就出发 第4季 2026")
        self.assertEqual(sanitize_folder_name("///"), "未命名影视")

    def test_should_exclude_file(self) -> None:
        kws = ["纯享", "花絮", "预告", "公众号"]
        exts = [".jpg", ".txt"]
        self.assertTrue(should_exclude_file("第1期 纯享版.mp4", kws, exts))
        self.assertTrue(should_exclude_file("关注公众号领资源.jpg", kws, exts))
        self.assertTrue(should_exclude_file("readme.TXT", kws, exts))
        self.assertFalse(should_exclude_file("现在就出发 第4季 第01期 4K.mp4", kws, exts))

    def test_save_share_recursive_dedup_and_filter(self) -> None:
        client = QuarkClient("fake_cookie=1")
        share = ShareInfo(
            pwd_id="pwd1",
            passcode="",
            pdir_fid="0",
            stoken="st1",
            items=[
                {"fid": "f1", "share_fid_token": "t1", "file_name": "EP01.mp4", "dir": False},
                {"fid": "f2", "share_fid_token": "t2", "file_name": "EP02.mp4", "dir": False},
                {"fid": "f3", "share_fid_token": "t3", "file_name": "EP02 花絮.mp4", "dir": False},
                {"fid": "f4", "share_fid_token": "t4", "file_name": "广告.jpg", "dir": False},
            ],
        )
        with (
            patch.object(client, "inspect_share", return_value=share),
            patch.object(client, "ensure_dir", return_value="dst_fid"),
            patch.object(
                client,
                "list_my_dir",
                return_value=[{"fid": "old1", "file_name": "EP01.mp4", "dir": False}],
            ),
            patch.object(client, "_save_batch", return_value=(True, "ok")) as mock_save,
        ):
            summary = client.save_share_recursive(
                "https://pan.quark.cn/s/pwd1",
                "/夸克转存/测试综艺",
                exclude_keywords=["花絮"],
                exclude_extensions=[".jpg"],
            )
            self.assertEqual(summary.saved_files, ["EP02.mp4"])
            self.assertEqual(summary.skipped_existing, 1)
            self.assertEqual(summary.skipped_filtered, 2)
            self.assertEqual(summary.errors, [])
            mock_save.assert_called_once_with("pwd1", "st1", "dst_fid", ["f2"], ["t2"])

    def test_inspect_share_deep_counts_nested_videos(self) -> None:
        client = QuarkClient("fake_cookie=1")
        root_share = ShareInfo(
            pwd_id="pwd_nest",
            passcode="",
            pdir_fid="0",
            stoken="st_nest",
            items=[{"fid": "dir1", "file_name": "防和谐壳目录", "dir": True}],
        )
        nested_items = [
            {"fid": "v1", "file_name": "EP01_4K.mkv", "dir": False},
            {"fid": "v2", "file_name": "EP02_4K.mp4", "dir": False},
            {"fid": "n1", "file_name": "说明.txt", "dir": False},
        ]
        with (
            patch.object(client, "inspect_share", return_value=root_share),
            patch.object(client, "list_share_dir", return_value=nested_items),
        ):
            info = client.inspect_share_deep("https://pan.quark.cn/s/pwd_nest")
        self.assertIsNotNone(info)
        self.assertEqual(info.video_count, 2)
        self.assertEqual(info.sample_file, "EP01_4K.mkv")


if __name__ == "__main__":
    unittest.main()
