"""Unit tests for config and StateStore."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from telequark.config import StateStore


class TestStateStore(unittest.TestCase):
    def test_cookie_and_tasks_crud(self) -> None:
        with TemporaryDirectory() as td:
            store = StateStore(Path(td), initial_cookie="init_ck=1")
            self.assertEqual(store.get_cookie(), "init_ck=1")

            store.set_cookie("Cookie: __puus=abc; __pus=xyz")
            self.assertEqual(store.get_cookie(), "__puus=abc; __pus=xyz")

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
            initial = store.list_channels(enabled_only=True)
            self.assertGreaterEqual(len(initial), 3)

            ok, _ = store.add_channel("https://t.me/s/my_test_ch", "测试频道")
            self.assertTrue(ok)
            ids = [c["id"] for c in store.list_channels()]
            self.assertIn("my_test_ch", ids)

            bad_ok, _ = store.add_channel("invalid channel!!", "bad")
            self.assertFalse(bad_ok)

            rm_ok, _ = store.remove_channel("my_test_ch")
            self.assertTrue(rm_ok)


if __name__ == "__main__":
    unittest.main()
