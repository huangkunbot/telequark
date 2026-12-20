"""Unit tests for Telegram channel HTML parsing, season matching, and PanSou parsing."""

import unittest
from unittest.mock import MagicMock, patch

from telequark.quark_client import ShareInfo
from telequark.search import (
    compute_relevance,
    parse_channel_html,
    parse_query,
    search_pansou,
    search_quark_links,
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

    def test_search_quark_links_prioritizes_multi_episode_collections(self) -> None:
        from telequark.search import SearchResult

        single = SearchResult(
            pwd_id="single1",
            share_url="https://pan.quark.cn/s/single1",
            title="喜人奇妙夜 最新单期",
            date="2026-12-20",
            channel="CH1",
            relevance=4,
        )
        pack = SearchResult(
            pwd_id="pack5",
            share_url="https://pan.quark.cn/s/pack5",
            title="喜人奇妙夜 合集",
            date="2026-12-19",
            channel="CH2",
            relevance=4,
        )
        fake_quark = MagicMock()
        fake_quark.cookie = "fake=1"

        def fake_deep(url: str) -> ShareInfo:
            if "single1" in url:
                return ShareInfo(
                    pwd_id="single1",
                    passcode="",
                    pdir_fid="0",
                    stoken="s1",
                    items=[{"fid": "d1", "file_name": "壳1", "dir": True}],
                    video_count=1,
                    sample_file="第02期下.mkv",
                )
            return ShareInfo(
                pwd_id="pack5",
                passcode="",
                pdir_fid="0",
                stoken="s2",
                items=[{"fid": "d2", "file_name": "壳2", "dir": True}],
                video_count=5,
                sample_file="第01期上.mp4",
            )

        fake_quark.inspect_share_deep.side_effect = fake_deep
        with patch("telequark.search.search_pansou", return_value=[single, pack]):
            out = search_quark_links(
                "喜人奇妙夜",
                [],
                quark_client=fake_quark,
                pansou_url="http://127.0.0.1:8888",
            )
        self.assertEqual([r.pwd_id for r in out], ["pack5", "single1"])
        self.assertEqual(out[0].video_count, 5)
        self.assertEqual(out[0].preview, "第01期上.mp4")


if __name__ == "__main__":
    unittest.main()
