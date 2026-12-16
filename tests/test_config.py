"""Unit tests for config and StateStore (verifying zero built-in channels)."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from telequark.config import DEFAULT_CHANNELS, StateStore


class TestStateStore(unittest.TestCase):
    def test_no_builtin_channels_by_default(self) -> None:
        self.assertEqual(DEFAULT_CHANNELS, [])
        with TemporaryDirectory() as td:
            store = StateStore(Path(td))
            self.assertEqual(store.list_channels(), [])

    def test_cookie_search_urls_and_tasks_crud(self) -> None:
        with TemporaryDirectory() as td:
            store = StateStore(Path(td), initial_cookie="init_ck=1")
            self.assertEqual(store.get_cookie(), "init_ck=1")

            store.set_cookie("Cookie: __puus=abc; __pus=xyz")
            self.assertEqual(store.get_cookie(), "__puus=abc; __pus=xyz")

            store.set_search_urls(
                pansou_url="http://127.0.0.1:8888/",
                custom_search_url="http://127.0.0.1:9000/s?q={keyword}",
            )
            self.assertEqual(
                store.get_search_urls(),
                ("http://127.0.0.1:8888", "http://127.0.0.1:9000/s?q={keyword}"),
            )

            ok, _ = store.add_task("现在就出发", "https://pan.quark.cn/s/abc123", "/夸克转存/现在就出发")
            self.assertTrue(ok)
            ok2, _ = store.add_task("现在就出发", "https://pan.quark.cn/s/abc123", "/夸克转存/现在就出发")
            self.assertFalse(ok2)
            self.assertEqual(len(store.list_tasks()), 1)

            removed_ok, removed_name = store.remove_task(0)
            self.assertTrue(removed_ok)
            self.assertEqual(removed_name, "现在就出发")
            self.assertEqual(len(store.list_tasks()), 0)

    def test_channels_crud(self) -> None:
        with TemporaryDirectory() as td:
            store = StateStore(Path(td))
            ok, _ = store.add_channel("https://t.me/s/my_test_ch", "测试频道")
            self.assertTrue(ok)
            ids = [c["id"] for c in store.list_channels()]
            self.assertEqual(ids, ["my_test_ch"])

            bad_ok, _ = store.add_channel("invalid channel!!", "bad")
            self.assertFalse(bad_ok)

            rm_ok, _ = store.remove_channel("my_test_ch")
            self.assertTrue(rm_ok)
            self.assertEqual(store.list_channels(), [])


if __name__ == "__main__":
    unittest.main()
