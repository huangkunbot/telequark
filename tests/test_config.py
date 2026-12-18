"""Unit tests for config, StateStore, multi-user accounts, and task ownership RBAC."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from telequark.config import DEFAULT_CHANNELS, StateStore, hash_password, verify_password


class TestStateStore(unittest.TestCase):
    def test_no_builtin_channels_by_default(self) -> None:
        self.assertEqual(DEFAULT_CHANNELS, [])
        with TemporaryDirectory() as td:
            store = StateStore(Path(td))
            self.assertEqual(store.list_channels(), [])

    def test_password_hashing_and_verification(self) -> None:
        h = hash_password("Secret123")
        self.assertTrue(h.startswith("pbkdf2_sha256$"))
        self.assertTrue(verify_password("Secret123", h))
        self.assertFalse(verify_password("WrongPass", h))
        self.assertFalse(verify_password("Secret123", "malformed"))

    def test_multi_user_lifecycle_and_last_admin_guard(self) -> None:
        with TemporaryDirectory() as td:
            store = StateStore(Path(td), admin_user="admin", admin_password="admin_pw")
            self.assertTrue(store.has_users())

            # Authenticate admin with explicit username and with blank username fallback
            u1 = store.authenticate_user("admin", "admin_pw")
            self.assertIsNotNone(u1)
            self.assertEqual(u1["role"], "admin")
            u_blank = store.authenticate_user("", "admin_pw")
            self.assertIsNotNone(u_blank)
            self.assertEqual(u_blank["username"], "admin")
            self.assertIsNone(store.authenticate_user("admin", "bad_pw"))

            # Create family member
            ok, _ = store.create_user("mama", "1234", display_name="妈妈", role="member")
            self.assertTrue(ok)
            dup_ok, _ = store.create_user("MAMA", "1234")
            self.assertFalse(dup_ok)

            # Authenticate member & check password hash never leaks in list_users
            m = store.authenticate_user("mama", "1234")
            self.assertIsNotNone(m)
            self.assertEqual(m["role"], "member")
            for listed in store.list_users():
                self.assertNotIn("password_hash", listed)

            # Disable member -> authenticate must fail
            ok_dis, _ = store.update_user("mama", enabled=False)
            self.assertTrue(ok_dis)
            self.assertIsNone(store.authenticate_user("mama", "1234"))

            # Re-enable and reset password
            store.update_user("mama", enabled=True, password="5678")
            self.assertIsNotNone(store.authenticate_user("mama", "5678"))

            # Guard against disabling, demoting, or deleting last active admin or self
            self.assertFalse(store.update_user("admin", enabled=False)[0])
            self.assertFalse(store.update_user("admin", role="member")[0])
            self.assertFalse(store.delete_user("admin", acting_user="admin")[0])
            self.assertFalse(store.delete_user("admin", acting_user="mama")[0])

            # Delete member succeeds
            self.assertTrue(store.delete_user("mama", acting_user="admin")[0])
            self.assertIsNone(store.get_user("mama"))

    def test_task_ownership_rbac(self) -> None:
        with TemporaryDirectory() as td:
            store = StateStore(Path(td), admin_user="admin", admin_password="admin_pw")
            store.add_task("剧A", "https://pan.quark.cn/s/aaa111", "/夸克转存/剧A", added_by="admin")
            store.add_task("剧B", "https://pan.quark.cn/s/bbb222", "/夸克转存/剧B", added_by="mama")

            # Member cannot delete admin's task
            ok_deny, msg_deny = store.remove_task(0, requester="mama", is_admin=False)
            self.assertFalse(ok_deny)
            self.assertIn("仅可删除自己", msg_deny)

            # Member can delete own task
            ok_own, name_own = store.remove_task(1, requester="mama", is_admin=False)
            self.assertTrue(ok_own)
            self.assertEqual(name_own, "剧B")

            # Admin can delete remaining task
            ok_adm, name_adm = store.remove_task(0, requester="admin", is_admin=True)
            self.assertTrue(ok_adm)
            self.assertEqual(name_adm, "剧A")

    def test_pending_replacement_and_rbac(self) -> None:
        with TemporaryDirectory() as td:
            store = StateStore(Path(td), admin_user="admin", admin_password="admin_pw")
            store.add_task("剧A", "https://pan.quark.cn/s/oldA", "/夸克转存/剧A", added_by="admin")
            store.add_task("剧B", "https://pan.quark.cn/s/oldB", "/夸克转存/剧B", added_by="mama")

            tasks = store.list_tasks()
            self.assertTrue(tasks[0].get("id"))
            self.assertTrue(tasks[1].get("id"))

            pid_a = store.set_task_pending_replacement(
                tasks[0]["id"],
                "https://pan.quark.cn/s/oldA",
                [{"title": "剧A 新源", "share_url": "https://pan.quark.cn/s/newA"}],
            )
            pid_b = store.set_task_pending_replacement(
                tasks[1]["id"],
                "https://pan.quark.cn/s/oldB",
                [{"title": "剧B 新源", "share_url": "https://pan.quark.cn/s/newB"}],
            )
            self.assertIsNotNone(pid_a)
            self.assertIsNotNone(pid_b)

            # Member cannot replace or dismiss admin's task
            ok_deny, msg_deny, _ = store.replace_task_share_url(
                pid_a, 0, requester="mama", is_admin=False
            )
            self.assertFalse(ok_deny)
            self.assertIn("仅可操作自己", msg_deny)
            ok_dismiss_deny, _ = store.clear_task_pending_replacement(
                tasks[0]["id"], requester="mama", is_admin=False
            )
            self.assertFalse(ok_dismiss_deny)

            # Member can replace own task; pending_replacement clears after replace
            ok_rep, _, updated = store.replace_task_share_url(
                pid_b, 0, requester="mama", is_admin=False
            )
            self.assertTrue(ok_rep)
            self.assertEqual(updated["share_url"], "https://pan.quark.cn/s/newB")
            self.assertNotIn("pending_replacement", updated)

            # Admin can dismiss admin task replacement
            ok_dismiss, dismissed_name = store.clear_task_pending_replacement(
                tasks[0]["id"], requester="admin", is_admin=True
            )
            self.assertTrue(ok_dismiss)
            self.assertEqual(dismissed_name, "剧A")
            self.assertNotIn("pending_replacement", store.list_tasks()[0])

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
