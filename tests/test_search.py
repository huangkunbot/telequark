"""Unit tests for Telegram channel HTML parsing, season matching, and PanSou parsing."""

import unittest
from unittest.mock import MagicMock, patch

from telequark.search import (
    compute_relevance,
    parse_channel_html,
    parse_query,
    search_pansou,
    season_matches_text,
)

SAMPLE_HTML = """
<div class="tgme_widget_message_wrap">
  <div class="tgme_widget_message_text">🎬 名称：现在就出发 第四季 (2026) 4K 持续更新<br/>链接：https://pan.quark.cn/s/abc12345<br/>提取码：8x9k</div>
  <time datetime="2026-12-15T10:00:00+00:00"></time>
</div>
<div class="tgme_widget_message_wrap">
  <div class="tgme_widget_message_text">现在就出发 第三季 全集 1080P<br/>https://pan.quark.cn/s/old33333</div>
  <time datetime="2025-12-15T10:00:00+00:00"></time>
</div>
<div class="tgme_widget_message_wrap">
  <div class="tgme_widget_message_text">2026年11月28日 短剧更新目录 15<br/>https://pan.quark.cn/s/zzz99999</div>
  <time datetime="2026-12-16T10:00:00+00:00"></time>
</div>
<div class="tgme_widget_message_wrap">
  <div class="tgme_widget_message_text">即兴演说：脱颖而出的秘密法则<br/>https://pan.quark.cn/s/yyy88888</div>
  <time datetime="2026-12-11T10:00:00+00:00"></time>
</div>
"""


class TestSearch(unittest.TestCase):
    def test_parse_query_extracts_season(self) -> None:
        self.assertEqual(parse_query("现在就出发 4"), ("现在就出发", "4"))
        self.assertEqual(parse_query("现在就出发第四季"), ("现在就出发", "4"))
        self.assertEqual(parse_query("现在就出发 S04"), ("现在就出发", "4"))
        self.assertEqual(parse_query("大侦探"), ("大侦探", None))

    def test_season_matches_text(self) -> None:
        self.assertTrue(season_matches_text("4", "现在就出发 第四季 (2026)"))
        self.assertTrue(season_matches_text("4", "现在就出发 S04 4K"))
        self.assertFalse(season_matches_text("4", "现在就出发 第三季 4K"))

    def test_compute_relevance_ranks_exact_season_above_older_and_drops_noise(self) -> None:
        s4 = compute_relevance("现在就出发 4", "现在就出发 第四季 (2026)", "现在就出发 第四季")
        s3 = compute_relevance("现在就出发 4", "现在就出发 第三季", "现在就出发 第三季")
        noise1 = compute_relevance("现在就出发 4", "2026年11月28日 短剧更新目录 15", "短剧更新目录 15")
        noise2 = compute_relevance("现在就出发 4", "即兴演说：脱颖而出的秘密法则", "即兴演说")
        self.assertGreater(s4, s3)
        self.assertGreater(s3, 0)
        self.assertEqual(noise1, 0)
        self.assertEqual(noise2, 0)

    def test_parse_channel_html_filters_noise_and_keeps_passcode(self) -> None:
        results = parse_channel_html(SAMPLE_HTML, "夸克云盘影视资源", "现在就出发 4")
        self.assertEqual(len(results), 2)
        results.sort(key=lambda x: (x.relevance, x.date), reverse=True)
        self.assertEqual(results[0].pwd_id, "abc12345")
        self.assertEqual(results[0].share_url, "https://pan.quark.cn/s/abc12345?pwd=8x9k")
        self.assertEqual(results[1].pwd_id, "old33333")

    def test_search_pansou_parses_merged_quark_results(self) -> None:
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            "data": {
                "merged_by_type": {
                    "quark": [
                        {
                            "url": "https://pan.quark.cn/s/pan11111",
                            "password": "ab12",
                            "note": "现在就出发 第四季 4K 持续更新",
                            "datetime": "2026-12-16T08:00:00Z",
                            "source": "PanSou-TG",
                        },
                        {
                            "url": "https://pan.quark.cn/s/noise222",
                            "note": "完全无关电影",
                            "datetime": "2026-12-16T08:00:00Z",
                        },
                    ]
                }
            }
        }
        with patch("telequark.search.requests.get", return_value=mock_resp):
            res = search_pansou("http://127.0.0.1:8888", "现在就出发 4")
        self.assertEqual(len(res), 1)
        self.assertEqual(res[0].pwd_id, "pan11111")
        self.assertEqual(res[0].share_url, "https://pan.quark.cn/s/pan11111?pwd=ab12")


if __name__ == "__main__":
    unittest.main()
