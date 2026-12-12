import io
import unittest
from collections import deque
from types import SimpleNamespace

from pyemuera.console import Console
from pyemuera.errors import EraError, Unsupported
from pyemuera.html1824 import execute, parse_html, serialize
from pyemuera.v2_display import DisplayDocument
from pyemuera.v2_history import DisplayHistoryConsole


class PixelDisplay(unittest.TestCase):
    def setUp(self):
        self.console = Console(output=io.StringIO())
        self.console.gui_html = True
        self.console.ui = dict(color=0xCCCCCC, bgcolor=0x224466, alignment="LEFT",
                               font="Test", style=0)
        self.vm = SimpleNamespace(console=self.console, ui=self.console.ui,
                                  eval=lambda value: value, default_color=0xCCCCCC)
        self.calls = []

        def measure(text, style):
            self.calls.append((text, style["family"]))
            return {"width": sum(12 if c == "W" else 3 for c in text)}

        self.doc = DisplayDocument(measure)

    def screen(self, width=20):
        return self.doc.update(self.console, width, 60, line_height=12, font_size=10)

    def html(self, markup):
        # Quoted ERB literals avoid comma separation in parameter attributes.
        self.vm.eval = lambda _: markup
        execute(self.vm, {"name": "HTML_PRINT"}, '"unused"')

    def test_variable_width_wrap_hit_and_resize(self):
        self.console.write("ii")
        self.console.button_context = (89, "input", None)
        self.console.write("WW", True)
        screen = self.screen()
        self.assertEqual([n["text"] for n in screen["nodes"]], ["ii", "WW"])
        self.assertEqual([[(f["x"], f["width"]) for f in r["fragments"]]
                          for r in screen["rows"]], [[(0, 6), (6, 12)], [(0, 12)]])
        self.assertEqual([r["y"] for r in screen["rows"]], [36, 48])
        self.assertIsNone(self.doc.hit_test(7, 1))
        self.assertEqual(self.doc.hit_test(7, 37)["value"], "89")
        self.assertIsNone(self.doc.hit_test(18, 37))
        self.assertEqual(self.doc.hit_test(0, 36, scroll_y=12)["value_type"], "integer")
        self.assertTrue(self.calls)
        wide = self.screen(60)
        self.assertEqual(len(wide["rows"]), 1)
        self.assertEqual(wide["rows"][0]["y"], 48)
        self.assertEqual(wide["document_revision"], screen["document_revision"])
        self.assertNotEqual(wide["layout_revision"], screen["layout_revision"])
        self.assertEqual(self.screen(60), wide)

    def test_pending_commit_and_repeated_identical_line_identity(self):
        self.console.markup_lines = deque(maxlen=2)
        self.console.write("a")
        first = self.screen()
        self.console.write("b")
        appended = self.screen()
        n1, n2 = first["nodes"][0], appended["nodes"][0]
        self.assertEqual(n1["node_id"], n2["node_id"])
        self.assertNotEqual(n1["node_revision"], n2["node_revision"])
        self.console.write("", True)
        committed = self.screen()
        self.assertFalse(committed["rows"][0]["pending"])
        self.assertEqual(committed["nodes"][0], n2)
        self.assertNotEqual(committed["document_revision"], appended["document_revision"])
        self.console.write("ab", True)
        self.console.clear_lines(1)
        self.console.write("ab", True)
        self.console.write("ab", True)
        result = self.screen()
        self.assertEqual(result["history_first"], "3")
        self.assertEqual([n["node_id"] for n in result["nodes"]], ["3.0", "4.0"])

    def test_position_no_wrap_shape_and_explicit_break(self):
        self.html("<p align='left'><nobr><button value='x' pos='100' title='t'>"
                  "<b>WW</b></button><br><shape type='rect' param='50, -10, 100, 80'>"
                  "</nobr></p>")
        screen = self.screen()
        self.assertEqual(len(screen["rows"]), 2)
        self.assertEqual(self.console.line_count, 1)
        self.assertEqual([r["logical_line_id"] for r in screen["rows"]], ["1", "1"])
        box = screen["rows"][0]["fragments"][0]
        self.assertEqual((box["x"], box["width"]), (10, 24))
        self.assertEqual(self.doc.hit_test(10, 36)["title"], "t")
        self.assertIsNone(self.doc.hit_test(21, 36))
        self.assertTrue(screen["nodes"][0]["style"]["bold"])
        self.assertEqual(screen["nodes"][1]["geometry"], [5, -1, 10, 8])
        readback = "<br>".join(serialize(r) for r, _ in self.console.markup_display_lines(0))
        self.assertIn("pos='100'", readback)
        self.assertIn("param='50, -10, 100, 80'", readback)
        self.console.clear_lines(1)
        self.assertEqual(self.screen()["nodes"], [])

    def test_invalid_graphics_do_not_commit_prefix(self):
        for markup in ["prefix<img width='1'>", "<shape type='rect' param='1.5'>",
                       "<button pos='1'>x</button>", "<img src='x' height='2147483648'>"]:
            with self.subTest(markup=markup), self.assertRaises(EraError):
                self.html(markup)
            self.assertEqual(self.console.lines, deque())
        with self.assertRaises(Unsupported):
            parse_html("<img src='x'>")

    def test_image_name_and_unknown_shape_fallback(self):
        self.html("<img src='a&apos;b' srcb='b' height='050'><shape type='polygon' param='1'>")
        calls = []

        def resolve(tag, attrs, style):
            calls.append((tag, attrs))
            return {"asset_id": "pic", "asset_revision": "3", "geometry": [0, 0, 5, 5],
                    "advance": 5}

        self.doc.resolve_element = resolve
        image, fallback = self.screen()["nodes"]
        self.assertEqual(calls[0], ("img", {"src": "a'b", "srcb": "b", "height": 50}))
        self.assertEqual((image["type"], image["asset_revision"]), ("image", "3"))
        self.assertEqual((fallback["type"], fallback["text"]),
                         ("text", "<shape type='polygon' param='1'>"))

    def test_numbered_plain_print_buttons_and_html_opt_out(self):
        self.console.write("[1")
        self.console.style_override = (0xABCDEF, 0, 1)
        self.console.write("] Go  [0b10] Stay", True)
        self.html("[3] plain HTML")
        self.console.write("[1] [[2]]", True)
        n = self.screen(300)["nodes"]
        self.assertEqual([(p["text"], p.get("value")) for p in n],
                         [("[1", "1"), ("] Go  ", "1"), ("[0b10] Stay", "2"),
                          ("[3] plain HTML", None), ("[1] [[2]]", None)])
        self.assertEqual(self.console.lines[0], "[1] Go  [0b10] Stay")

    def test_native_shape_fraction_and_color_scope(self):
        self.html("<font color='#ff0000'><shape type='space' param='25'>"
                  "<shape type='rect' param='25'><shape type='rect' param='10' color='#a'></font>")
        screen = self.screen()
        self.assertEqual([f["width"] for f in screen["rows"][0]["fragments"]], [2, 3, 1])
        self.assertEqual(screen["nodes"][1]["color"], "#cccccc")
        self.assertEqual(screen["nodes"][2]["color"], "#00000A")

    def test_button_wrap_across_styles(self):
        self.html("iiii<button value='x'>ii<b>ii</b></button>")
        screen = self.doc.update(self.console, 20, 30, font_size=10, line_height=12,
                                 button_wrap=True)
        self.assertEqual([len(r["fragments"]) for r in screen["rows"]], [1, 2])
        self.assertEqual(len({n["button_id"] for n in screen["nodes"] if "value" in n}), 1)
        self.assertEqual(self.doc.hit_test(1, 19)["value"], "x")

    def readback(self, index=0, width=20):
        return self.doc.printed_html(self.console, index, width, font_size=10, line_height=12,
                                     button_wrap=False, default_color=0xCCCCCC, default_font="Test")

    def test_readback_uses_physical_wrap_without_presenting(self):
        self.html("<button value='x'>ii<b>WW</b></button><br>tail")
        self.console.write("pending")
        self.assertEqual(self.readback(), "<p align='left'><nobr><button value='x'>ii<b>W</b>"
                         "</button><br><button value='x'><b>W</b></button><br>tail</nobr></p>")
        self.assertEqual(self.readback(1), "")
        self.assertEqual((self.doc.document_revision, self.doc.layout_revision), (0, 0))
        self.assertIsNone(self.doc.hit_test(1, 1))
        self.assertEqual(self.console.line_count, 1)
        self.assertEqual(len(self.screen()["rows"]), 5)  # Pending text also wraps.
        before = self.doc.hit_test(1, 13)
        self.readback(width=400)
        self.assertEqual(self.doc.hit_test(1, 13), before)

    def test_readback_preserves_adjacent_buttons_and_fallback_alt_text(self):
        self.html("<button value='x'>a</button><button value='x'>b</button>"
                  "<img src='missing'><shape type='space' param='100'>")
        self.assertEqual(self.readback(), "<p align='left'><nobr><button value='x'>a</button>"
                         "<button value='x'>b</button><br><img src='missing'>"
                         "<br><shape type='space' param='100'></nobr></p>")
        self.assertEqual(len(self.screen()["rows"]), 3)
        first = self.readback()
        self.console.write("next", True)
        self.assertEqual(self.readback(1), first)
        self.assertEqual(self.readback(), "<p align='left'><nobr>next</nobr></p>")

    def test_rolled_history_keeps_original_logical_id(self):
        self.console.markup_lines = deque(maxlen=2)
        self.screen()
        self.html("a<br>b<br>c")
        screen = self.screen()
        self.assertEqual([n["text"] for n in screen["nodes"]], ["b", "c"])
        self.assertEqual([n["logical_line_id"] for n in screen["nodes"]], ["1", "1"])
        self.assertEqual(screen["history_first"], "2")

    def test_column_padding_measures_the_config_font_then_the_active_font(self):
        console = DisplayHistoryConsole(output=io.StringIO())
        console.ui = self.console.ui
        console.owner = SimpleNamespace(frames=SimpleNamespace(document=self.doc),
                                        vm=SimpleNamespace(data=SimpleNamespace(config={"フォント名":"Default"})))
        # Four spaces span 12px. W alone spans 12px and never loses a letter.
        self.assertEqual(console.gui_column_text("W", "right", 4), "W")
        self.assertEqual(console.gui_column_text("W", "left", 4), "W ")
        self.assertEqual(console.gui_column_text("i", "right", 4), "   i")
        self.assertEqual(console.gui_column_text("WWWW", "right", 4), "WWWW")
        self.assertIn(("    ", "Default"), self.calls)
        self.assertIn(("   W", "Test"), self.calls)

    def test_native_physical_maxlog_readback_clear_and_linecount(self):
        console = DisplayHistoryConsole(output=io.StringIO())
        console.ui = self.console.ui
        console.owner = SimpleNamespace(
            frames=SimpleNamespace(document=self.doc, layout_options=lambda: {
                "font_size": 10, "line_height": 12, "button_wrap": False}),
            vm=SimpleNamespace(host_adapter=SimpleNamespace(client_size=lambda: (6, 60))))
        console.configure_history(3)
        self.vm.console = self.console = console
        self.html("abcdefgh<br>ij")
        self.assertEqual(list(console.log_lines), ["ef", "gh", "ij"])
        self.assertEqual(console.line_count, 1)
        self.assertEqual(self.readback(width=100), "<p align='left'><nobr>ef<br>gh<br>ij</nobr></p>")
        display = self.screen(width=100)
        self.assertEqual([n["text"] for n in display["nodes"]], ["ef", "gh", "ij"])
        self.assertEqual(len({r["logical_line_id"] for r in display["rows"]}), 1)
        console.write("k", True)
        self.assertEqual(list(console.log_lines), ["gh", "ij", "k"])
        console.clear_lines(1)
        self.assertEqual(console.line_count, 1)
        self.assertIn("gh<br>ij", self.readback(width=100))
        console.clear_lines(1)
        self.assertEqual(self.readback(), "")
        self.assertEqual(console.line_count, 1)
        console.write("z", True)
        self.assertEqual(console.line_count, 2)
