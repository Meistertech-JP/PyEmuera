"""Font preference must not alter the text or Emuera's logical widths."""
import unittest
from pyemuera.v2_display import DisplayDocument


class FontLanguageTests(unittest.TestCase):
    def setUp(self):
        try:
            from tools.reference_gui.font_choice import choose, key
        except ImportError as exc:
            self.skipTest(str(exc))
        self.faces = {key(n): n for n in ("Noto Sans CJK HK", "Noto Sans CJK JP",
                      "Noto Sans Mono CJK JP", "Noto Serif CJK JP", "Noto Sans CJK KR",
                      "Noto Sans CJK SC", "Noto Sans CJK TC", "Other")}
        self.pick = lambda name, lang: choose(self.faces, name, lang, "Other")[0]

    def test_missing_monospace_and_serif(self):
        self.assertEqual(self.pick("ＭＳ ゴシック", "JAPANESE"), "Noto Sans Mono CJK JP")
        self.assertEqual(self.pick("ＭＳ 明朝", "ja"), "Noto Serif CJK JP")
        self.assertEqual(self.pick("", "ja-JP"), "Noto Sans CJK JP")

    def test_explicit_family_and_platform_default(self):
        self.assertEqual(self.pick("Noto Sans CJK HK", "ja"), "Noto Sans CJK HK")
        self.assertEqual(self.pick("other", "ko"), "Other")
        self.assertEqual(self.pick("", "en"), "Other")
        self.faces.clear()
        self.assertEqual(self.pick("MS Gothic", "ja"), "Other")

    def test_regional_variants(self):
        for lang, suffix in [("ko", "KR"), ("CHINESE_HANS", "SC"), ("zh", "SC"),
                             ("zh-TW", "TC"), ("zh-Hant", "TC"), ("zh-HK", "HK")]:
            self.assertEqual(self.pick("", lang), "Noto Sans CJK " + suffix)

    def test_measure_keeps_original_text_and_legacy_style(self):
        calls = []
        def measure(text, style):
            calls.append((text, dict(style)))
            return {"width": 27}
        style = dict(family="ＭＳ ゴシック", size_px=18, bold=False, italic=False)
        doc = DisplayDocument(measure)
        self.assertEqual(doc.text_width("人、。", style), 27)
        self.assertEqual(calls, [("人、。", style)])
        doc.font_language = "JAPANESE"
        doc.invalidate_metrics()
        doc.text_width("人、。", style)
        self.assertEqual(calls[-1], ("人、。", dict(style, language="JAPANESE")))
        self.assertNotIn("language", style)
