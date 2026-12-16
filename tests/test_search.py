"""Unit tests for Telegram channel HTML parsing and relevance ranking."""

import unittest

from telequark.search import compute_relevance, parse_channel_html

SAMPLE_HTML = """
<div class="tgme_widget_message_wrap">
  <div class="tgme_widget_message_text">🎬 名称：现在就出发 第四季 (2026) 4K 持续更新<br/>链接：https://pan.quark.cn/s/abc12345<br/>提取码：8x9k</div>
  <time datetime="2026-12-15T10:00:00+00:00"></time>
</div>
<div class="tgme_widget_message_wrap">
  <div class="tgme_widget_message_text">野生的大魔王出现了！第二季<br/>https://pan.quark.cn/s/zzz99999</div>
  <time datetime="2026-12-16T10:00:00+00:00"></time>
</div>
"""


class TestSearch(unittest.TestCase):
    def test_compute_relevance_filters_noise(self) -> None:
        self.assertEqual(
            compute_relevance("现在就出发", "现在就出发 第四季 (2026)", "现在就出发 第四季"),
            3,
        )
        self.assertEqual(
            compute_relevance("现在就出发", "野生的大魔王出现了", "野生的大魔王出现了"),
            0,
        )

    def test_parse_channel_html_extracts_passcode_and_filters_unrelated(self) -> None:
        results = parse_channel_html(SAMPLE_HTML, "夸克云盘影视资源", "现在就出发")
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].pwd_id, "abc12345")
        self.assertEqual(results[0].share_url, "https://pan.quark.cn/s/abc12345?pwd=8x9k")
        self.assertEqual(results[0].date, "2026-12-15")
        self.assertIn("现在就出发", results[0].title)


if __name__ == "__main__":
    unittest.main()
