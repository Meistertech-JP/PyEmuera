"""v24 printing boundaries through a real JSONL process.

On Windows set PYEMUERA_NATIVE_DISPLAY_TEST=1 to run the same ERB against the
pinned original. SURVEY_REPO selects the Survey checkout used by the A07 oracle.
"""
import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from test_jsonl_v2_process import Peer


# Two separate buttons: advances of 720 px and floor(param * 18 / 100) px.
# Totals straddle both limits: 756, 757, 758, 759, 760, 761 px.
PARAMS = (200, 206, 212, 217, 223, 229)
TOTALS = (756, 757, 758, 759, 760, 761)
LEFT = "<button value='1'><shape type='space' param='4000'></button>"


def right(param):
    return f"<button value='2'><shape type='space' param='{param}'></button>"


def markup(text):
    return f"<p align='left'><nobr>{text}</nobr></p>"


def shape_program():
    lines = []
    for index, param in enumerate(PARAMS):
        lines.append(f'HTML_PRINT "{LEFT}{right(param)}"')
        lines.append(f"RESULTS:{index} '= HTML_GETPRINTEDSTR()")
    return "\n".join(lines)


LF_PROGRAM = """A = LINECOUNT
PRINTPLAINFORM A%UNICODE(10)%B
B = LINECOUNT - A
RESULTS:10 '= HTML_POPPRINTINGSTR()
RESULTS:11 '= HTML_POPPRINTINGSTR()
PRINTPLAINFORM [7]%UNICODE(10)%%UNICODE(10)%C%UNICODE(10)%
PRINTL tail
RESULTS:12 '= HTML_GETPRINTEDSTR()
C = LINECOUNT - A
PRINTFORM X%UNICODE(10)%Y
D = LINECOUNT - A
RESULTS:13 '= HTML_POPPRINTINGSTR()
RESULTS:14 '= HTML_GETPRINTEDSTR()
"""


class DisplayBoundaries(unittest.TestCase):
    def process(self, program, mode="TEXTRENDERER", width=760, configured_width=760, ack=True,
                *, extra_config=""):
        peer = Peer(self, "REDRAW 0\n" + program + "\nINPUT\nQUIT", width=width, ack=ack)
        (peer.game / "emuera.config").write_text(
            f"描画インターフェース:{mode}\nウィンドウ幅:{configured_width}\nフォントサイズ:18\n"
            + extra_config, encoding="utf-8-sig")
        self.assertTrue(peer.attach()["ok"])
        peer.event("input.requested")
        return peer

    def value(self, peer, name):
        return peer.call("get_variable", {"name": name})["result"]["variable"]["value"]

    def test_plain_lf_is_data_until_explicit_flush(self):
        peer = self.process(LF_PROGRAM)
        self.assertEqual([self.value(peer, v) for v in ("B", "C", "D")], ["0", "1", "2"])
        self.assertEqual([self.value(peer, f"RESULTS:{i}") for i in range(10,15)],
                         ["A\nB", "", markup("[7]\n\nC\ntail"), "Y", markup("X")])
        history = peer.call("display.history")["result"]
        self.assertEqual(history["lines"][-2:], ["[7]\n\nC\ntail", "X"])
        self.assertEqual(history["current"], "")
        screen = peer.call("display.snapshot")["result"]
        self.assertFalse(screen["hit_regions"])

    def test_pending_literal_lf_is_one_jsonl_row(self):
        peer = self.process("PRINTPLAINFORM %UNICODE(10)%A%UNICODE(10)%\nREDRAW 2", ack=False)
        frame = next(m for m in peer.seen if m.get("event") == "frame.present")
        at_redraw = {"snapshot_id": frame["frame_id"]}
        history = peer.call("display.history", at_redraw)["result"]
        self.assertEqual(history["current"], "\nA\n")
        screen = peer.call("display.snapshot", at_redraw)["result"]
        pending = [row for row in screen["rows"] if row["pending"]]
        self.assertEqual(len(pending), 1)
        node_id = pending[0]["fragments"][0]["node_id"]
        self.assertEqual(next(n["text"] for n in screen["nodes"] if n["node_id"] == node_id), "\nA\n")
        # INPUT flushes the same string into one completed log row.
        self.assertEqual(peer.call("display.history")["result"]["lines"], [*history["lines"], "\nA\n"])

    def test_pending_pop_and_right_alignment_use_the_same_wrap_as_commit(self):
        text = "w" * 80  # 720 px with the deterministic public-process host.
        program = f"ALIGNMENT RIGHT\nPRINTPLAIN {text}\nREDRAW 2\nRESULTS '= HTML_POPPRINTINGSTR()\nPRINTL {text}"
        for mode, pieces in (("TEXTRENDERER", [text[:79], "w"]), ("WINAPI", [text])):
            with self.subTest(mode=mode):
                peer = self.process(program, mode, 720, 720, ack=False)
                self.assertEqual(self.value(peer, "RESULTS"), "<br>".join(pieces))
                first = next(m for m in peer.seen if m.get("event") == "frame.present")
                screen = peer.call("display.snapshot", {"snapshot_id": first["frame_id"]})["result"]
                fragments = [r["fragments"][0] for r in screen["rows"] if r["pending"]]
                self.assertEqual([(f["x"], f["width"]) for f in fragments],
                                 [(720 - 9 * len(part), 9 * len(part)) for part in pieces])
                log = peer.call("display.history")["result"]["lines"]
                self.assertEqual(log[-len(pieces):], pieces)

    def test_1739_nonbutton_wrap_requires_button_wrap_and_a_prior_segment(self):
        # v24 TextRenderer fits 84 half-cells. A style change alone starts no segment.
        prefix = "x" * 82
        left = f"<button value='1'>{prefix}</button>"
        styled = "A<font color='#ff0000'>BCD</font>"
        program = f"""PRINTL START1739
A = LINECOUNT
PRINTBUTTON "{prefix}",1
PRINTL ABCD
B = LINECOUNT - A
RESULTS:0 '= HTML_GETPRINTEDSTR()
PRINTBUTTON "{prefix}",1
PRINT ABCD
REDRAW 2
RESULTS:1 '= HTML_POPPRINTINGSTR()
PRINTPLAIN {prefix}
PRINTL ABCD
HTML_PRINT "{left}{styled}"
HTML_PRINT "{prefix}<nonbutton title='t'>{styled}</nonbutton>"
HTML_PRINT "{prefix}{styled}"
HTML_PRINT "{prefix}<button value='2'>ABCD</button>"
HTML_PRINT "<nobr>{left}ABCD</nobr>"
PRINTBUTTON "{prefix}",1
PRINTL AB
PRINTBUTTON "{prefix}",1
PRINTL {'z' * 86}"""
        split, moved = [prefix + "AB", "CD"], [prefix, "ABCD"]
        for wrap, legacy in (("NO", "NO"), ("NO", "YES"), ("YES", "NO"), ("YES", "YES")):
            with self.subTest(wrap=wrap, legacy=legacy):
                peer = self.process(program, ack=False, extra_config=(
                    f"ButtonWrap:{wrap}\nCompatiLinefeedAs1739:{legacy}\n"))
                move = wrap == legacy == "YES"
                body = left + ("<br>ABCD" if move else "AB<br>CD")
                self.assertEqual(self.value(peer, "B"), "1")
                self.assertEqual(self.value(peer, "RESULTS:0"), markup(body))
                self.assertEqual(self.value(peer, "RESULTS:1"), body)
                frame = next(m for m in peer.seen if m.get("event") == "frame.present")
                view = peer.call("display.snapshot", {"snapshot_id": frame["frame_id"]})["result"]
                pending = [sum(f["width"] for f in r["fragments"]) for r in view["rows"] if r["pending"]]
                self.assertEqual(pending, [9 * len(s) for s in (moved if move else split)])
                log = peer.call("display.history")["result"]["lines"]
                tail = [prefix, "z" * 84, "zz"] if move else [prefix + "zz", "z" * 84]
                self.assertEqual(log[log.index("START1739") + 1:],
                                 (moved if move else split) * 4 + split
                                 + (moved if wrap == "YES" else split)
                                 + [prefix + "ABCD", prefix + "AB"] + tail)

    def test_wrap_readback_history_and_geometry_on_either_side_of_limit(self):
        for mode, width, limit in (("TEXTRENDERER", 760, 757), ("WINAPI", 760, 760),
                                   ("TEXTRENDERER", 756, 756)):
            with self.subTest(mode=mode, width=width):
                peer = self.process(shape_program(), mode, width)
                log = peer.call("display.history")["result"]["lines"]
                for index, (param, total) in enumerate(zip(PARAMS, TOTALS)):
                    separator = "<br>" if total > limit else ""
                    self.assertEqual(self.value(peer, f"RESULTS:{index}"), markup(LEFT + separator + right(param)))
                left_tag = "<shape type='space' param='4000'>"
                last_tag = f"<shape type='space' param='{PARAMS[-1]}'>"
                self.assertEqual(log[-2:], [left_tag, last_tag])
                self.assertEqual(len(log) - log.index(next(l for l in log if left_tag in l)),
                                 sum(1 + (total > limit) for total in TOTALS))
                screen = peer.call("display.snapshot")["result"]
                self.assertEqual(screen["width"], width)
                last = screen["rows"][-1]["fragments"]
                self.assertEqual([(f["x"], f["width"]) for f in last], [(0, 41)])

    @unittest.skipUnless(os.name == "nt" and os.getenv("PYEMUERA_NATIVE_DISPLAY_TEST") == "1",
                         "opt-in Windows original executable")
    def test_pinned_native_erb_observations(self):
        from a07_native_windows import original

        for mode, limit in (("TEXTRENDERER", 757), ("WINAPI", 760)):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as directory:
                game = Path(directory)
                exe = original(game)
                config = game / "emuera.config"
                config.write_text(config.read_text(encoding="cp932").replace(
                    "描画インターフェース:TEXTRENDERER", f"描画インターフェース:{mode}"), encoding="cp932")
                checks = ["PRINTFORML BD_COUNT={B},{C},{D}",
                          'PRINTFORML BD_POP=%REPLACE(RESULTS:10,UNICODE(10),"|")%',
                          'PRINTFORML BD_COMMIT=%REPLACE(HTML_TOPLAINTEXT(RESULTS:12),UNICODE(10),"|")%']
                for i in range(len(PARAMS)):
                    checks.append(f'PRINTFORML BD_WRAP{i}={{STRFIND(RESULTS:{i},"<br>") >= 0}}')
                source = "\n".join(["@SYSTEM_TITLE", LF_PROGRAM, shape_program(), *checks,
                                    "PRINTL BD_DONE", "OUTPUTLOG", "QUIT"])
                (game / "ERB/Main.ERB").write_text(source, encoding="utf-8-sig")
                log = game / "emuera.log"
                proc = subprocess.Popen([str(exe)], cwd=game)
                try:
                    end = time.monotonic() + 12
                    text = ""
                    while time.monotonic() < end:
                        if log.exists():
                            try:
                                text = log.read_text(encoding="utf-16")
                            except (PermissionError, UnicodeError):
                                pass
                        if "BD_DONE" in text or proc.poll() is not None:
                            break
                        time.sleep(.05)
                    lines = [line for line in text.splitlines() if line.startswith("BD_")]
                    self.assertEqual(lines, ["BD_COUNT=0,1,2", "BD_POP=A|B", "BD_COMMIT=[7]||C|tail",
                                     *(f"BD_WRAP{i}={int(total > limit)}" for i,total in enumerate(TOTALS)),
                                     "BD_DONE"], text[-1400:])
                finally:
                    if proc.poll() is None:
                        proc.terminate()
                    proc.wait(timeout=5)
                    # The process handle can signal before Windows unmaps the executable.
                    end = time.monotonic() + 3
                    while exe.exists():
                        try:
                            exe.unlink()
                        except PermissionError:
                            if time.monotonic() >= end:
                                raise
                            time.sleep(.05)
