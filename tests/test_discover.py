"""Unit tests for Douban trending discovery and allowlisted poster proxy."""

import unittest
from unittest.mock import MagicMock, patch

from telequark import discover


class TestDiscover(unittest.TestCase):
    def test_is_allowed_poster_url_ssrf_guard(self) -> None:
        self.assertTrue(discover.is_allowed_poster_url("https://img3.doubanio.com/view/photo/s_ratio_poster/public/p123.jpg"))
        self.assertTrue(discover.is_allowed_poster_url("https://doubanio.com/abc.jpg"))

        # Reject non-HTTPS, localhost, internal IP, and spoofed suffixes
        self.assertFalse(discover.is_allowed_poster_url("http://img3.doubanio.com/p123.jpg"))
        self.assertFalse(discover.is_allowed_poster_url("https://127.0.0.1/secret"))
        self.assertFalse(discover.is_allowed_poster_url("https://192.168.1.1/admin"))
        self.assertFalse(discover.is_allowed_poster_url("https://evil-doubanio.com/p.jpg"))
        self.assertFalse(discover.is_allowed_poster_url("https://doubanio.com.evil.com/p.jpg"))
        self.assertFalse(discover.is_allowed_poster_url("file:///etc/passwd"))

    def test_resolve_category_from_text(self) -> None:
        self.assertEqual(discover.resolve_category_from_text(""), "variety")
        self.assertEqual(discover.resolve_category_from_text("国产剧"), "cn_tv")
        self.assertEqual(discover.resolve_category_from_text("最新电影"), "movie_new")
        self.assertEqual(discover.resolve_category_from_text("电影"), "movie_hot")
        self.assertEqual(discover.resolve_category_from_text("动漫"), "anime")

    def test_fetch_trending_parses_and_caches(self) -> None:
        discover._CACHE.clear()
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            "subjects": [
                {
                    "id": "3651234",
                    "title": "现在就出发 第二季",
                    "rate": "8.8",
                    "cover": "https://img3.doubanio.com/view/photo/s_ratio_poster/public/p1.jpg",
                    "url": "https://movie.douban.com/subject/3651234/",
                    "is_new": True,
                }
            ]
        }
        with patch("telequark.discover.requests.get", return_value=mock_resp) as mock_get:
            res1 = discover.fetch_trending("variety", limit=12)
            res2 = discover.fetch_trending("variety", limit=12)

        self.assertEqual(len(res1), 1)
        self.assertEqual(res1[0]["title"], "现在就出发 第二季")
        self.assertEqual(res1[0]["rate"], "8.8")
        self.assertEqual(res1, res2)
        self.assertEqual(mock_get.call_count, 1)


if __name__ == "__main__":
    unittest.main()
