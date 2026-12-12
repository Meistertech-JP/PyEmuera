"""Build a private standalone archive and exercise the real command line."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zipfile

from tools import build_pyz
from tools.reference_gui import wire

ROOT = Path(__file__).resolve().parents[1]


class StandaloneLaunch(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.base = Path(tmp.name).resolve()
        cls.game, cls.cwd = cls.base / "日本語 単体", cls.base / "other game"
        for folder, text in ((cls.game, "NEXT_TO_ARCHIVE"), (cls.cwd, "IN_CWD")):
            (folder / "ERB").mkdir(parents=True)
            (folder / "CSV").mkdir()
            (folder / "ERB/Main.ERB").write_text(
                "@SYSTEM_TITLE\nPRINTL " + text + "\nINPUT\nPRINTFORML VALUE {RESULT}\nQUIT\n",
                encoding="utf-8-sig")
        cls.pyz = cls.game / "名前 変更.pyz"
        cls.digest = build_pyz.build(ROOT, cls.pyz)
        cls.env = dict(wire.child_environment(), PYEMUERA_CONFIG_HOME=str(cls.base / "prefs"),
                       PYTHONIOENCODING="utf-8", PYTHONUTF8="1")

    def command(self, *args, data=b"", status=0):
        result = subprocess.run([sys.executable, "-B", "-S", str(self.pyz), *map(str, args)],
                                cwd=self.cwd, input=data, capture_output=True, timeout=20, env=self.env)
        self.assertEqual(result.returncode, status, (result.stdout, result.stderr))
        return result

    @unittest.skipUnless(sys.platform == "win32" or sys.platform.startswith("linux"),
                         "Windows and Linux GUI instance registries")
    def test_gui_instance_name_and_last_owner_across_processes(self):
        from contextlib import ExitStack
        from tools.reference_gui.instances import register
        helper = """
import sys
sys.path.insert(0, sys.argv[1])
from tools.reference_gui.instances import register
with register(sys.argv[2]) as previous:
    print(int(previous))
"""
        def other(entry):
            return subprocess.check_output(
                [sys.executable, "-I", "-B", "-S", "-c", helper, str(self.pyz), str(entry)],
                env=self.env, cwd=self.cwd, timeout=15).strip()

        entry = self.game / (self.base.name + ".pyz")
        other_directory = self.cwd / entry.name.upper()
        with ExitStack() as lifetime:
            with register(entry) as previous:
                self.assertFalse(previous)
                self.assertEqual(other(other_directory), b"1")
                self.assertEqual(other(entry.with_name("renamed-" + entry.name)), b"0")
                self.assertTrue(lifetime.enter_context(register(entry)))
            self.assertEqual(other(other_directory), b"1")
        self.assertEqual(other(other_directory), b"0")

    def test_startup_policy_reads_fixed_value_before_game_and_refuses_other_keys(self):
        from tools.reference_gui.instances import startup_policy
        with tempfile.TemporaryDirectory() as directory:
            game = Path(directory)
            (game / "CSV").mkdir()
            (game / "ERB").mkdir()
            (game / "emuera.config").write_text("AllowMultipleInstances:YES\n", encoding="ascii")
            fixed = game / "CSV/_fixed.config"
            for value in ("NO", "YES"):
                fixed.write_text("AllowMultipleInstances:" + value + "\n", encoding="ascii")
                peer = wire.Pipe(wire.engine_command(self.pyz) + [
                    str(game), "--jsonl-api", "--jsonl-version", "2"], env=self.env)
                try:
                    hello = startup_policy(peer)
                    if value == "NO":
                        self.assertIsNone(hello)
                    else:
                        envelope = {k: hello[k] for k in ("protocol", "session", "epoch")}
                        for method, params in (("config.get", {"key": "TextEditor"}),
                                               ("config.set", {"key": "AllowMultipleInstances", "value": False})):
                            peer.send(dict(envelope, id=method, method=method, params=params))
                            self.assertEqual(peer.receive(5)["error"]["code"], "not_attached")
                        peer.send(dict(envelope, id="end", method="shutdown", params={}))
                    self.assertEqual(peer.proc.wait(timeout=5), 0)
                finally:
                    peer.close()
                self.assertFalse((game / ".pyemuera").exists())

    def test_deterministic_and_complete_public_inputs(self):
        self.assertEqual(build_pyz.build(ROOT, self.base / "second.pyz"), self.digest)
        with zipfile.ZipFile(self.pyz) as archive:
            files = archive.namelist()
            self.assertEqual(files, sorted(set(files)))
            expected = {"tools/__init__.py", "tools/reference_gui/ui_strings.json"}
            expected.update(p.relative_to(ROOT).as_posix() for p in (ROOT / "tools/reference_gui").glob("*.py"))
            expected.update("examples/translation/" + name for name in
                            ("deepl-free.json", "local-plamo2.json", "local-plamo3.json", "openai.json"))
            self.assertEqual({p for p in files if p.startswith(("tools/", "examples/"))}, expected)
            for name in expected:
                self.assertEqual(archive.read(name), (ROOT / name).read_bytes(), name)

    def test_embedded_resources_without_extraction_or_source_engine(self):
        script = """
import sys
from pathlib import Path
z = Path(sys.argv[1])
sys.path.insert(0, str(z))
from tools.reference_gui import wire, translation_profiles as profiles, i18n
from pyemuera import launch
assert wire.default_engine(wire.ROOT) == z
assert i18n.text('ja','native.title') and i18n.text('en','native.title')
assert profiles.template('deepl_pro')['id'] == 'deepl-pro'
assert profiles.template('openai')['id'] == 'openai'
assert profiles.template('plamo','raw2')['id'] == 'local-plamo2'
p, env = wire.translation_settings(None, wire.BUNDLED_PROFILES / 'local-plamo3.json')
assert p['id'] == 'local-plamo3'
assert 'pyemuera.runtime' not in sys.modules and 'tkinter' not in sys.modules
"""
        result = subprocess.run([sys.executable, "-B", "-S", "-c", script, str(self.pyz)], cwd=self.cwd,
                                env=self.env, capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        for directory in (self.game, self.cwd):
            for name in ("tools", "examples"):
                self.assertFalse((directory / name).exists())

    def test_cli_cwd_positional_and_redirected_stdin(self):
        for args, expected in (([], b"IN_CWD"), (["--cli"], b"IN_CWD"), ([self.game], b"NEXT_TO_ARCHIVE")):
            with self.subTest(args=args):
                result = self.command(*args, data=b"42\n")
                self.assertIn(expected, result.stdout)
                self.assertIn(b"VALUE 42", result.stdout)
        rejected = self.command("--gui", self.game, status=2)
        self.assertFalse(rejected.stdout)
        self.assertIn(b"--cli", rejected.stderr)

    def test_batch_and_documentation(self):
        self.assertIn(b"--gui", self.command("--help").stdout)
        self.assertTrue(self.command("--version").stdout.startswith(b"PyEmuera "))
        self.assertEqual(json.loads(self.command("--describe", "PRINTL").stdout)["name"], "PRINTL")
        self.assertIn(b"static scan", self.command("--check").stdout)
        self.command("--analysis", self.cwd / "ERB")
        self.assertTrue((self.cwd / "Analysis.log").is_file())
        tape = self.base / "input.txt"
        tape.write_text("75\n", encoding="utf-8")
        report = self.base / "report.json"
        recorded = self.base / "replay.json"
        out = self.command("--inputs", tape, "--record-inputs", recorded, "--session-report", report)
        self.assertIn(b"VALUE 75", out.stdout)
        self.assertEqual(json.loads(report.read_bytes())["outcome"], "quit")
        self.assertIn(b"VALUE 75", self.command("--inputs", recorded).stdout)

    def test_absent_stdin_acts_like_eof_for_each_service(self):
        script = """
import runpy, sys
sys.argv = sys.argv[1:]
sys.stdin = None
runpy.run_path(sys.argv[0], run_name="__main__")
"""
        for args, status in ((["--jsonl-api"], 1), (["--jsonl-api", "--jsonl-version", "2"], 0),
                             (["--translation-jsonl"], 0)):
            with self.subTest(args=args):
                proc = subprocess.run([sys.executable, "-B", "-S", "-c", script, self.pyz, *args],
                                      env=self.env, cwd=self.cwd, capture_output=True, timeout=15)
                self.assertEqual(proc.returncode, status, proc.stderr)
                messages = [json.loads(line) for line in proc.stdout.splitlines()]
                self.assertEqual(messages[0]["type"], "hello")
                if status:
                    self.assertEqual(messages[-1]["error"]["code"], "E_INPUT_EOF")
                elif "--jsonl-api" in args:
                    self.assertEqual(messages[-1]["reason"], "eof")
                else:
                    self.assertFalse(messages[0]["configured"])

    def test_public_services_handshake_and_shutdown(self):
        for args, protocol in (([str(self.game), "--jsonl-api"], "pyemuera.jsonl.1"),
                               ([str(self.game), "--jsonl-api", "--jsonl-version=2"], "pyemuera.jsonl.2"),
                               (["--translation-jsonl"], "pyemuera.translation.1")):
            with self.subTest(protocol=protocol):
                peer = wire.Pipe(wire.engine_command(self.pyz) + args, env=self.env)
                try:
                    hello = peer.receive(10)
                    self.assertEqual((hello["type"], hello["protocol"]), ("hello", protocol))
                    request = {k: hello[k] for k in ("protocol", "session", "epoch") if k in hello}
                    peer.send(dict(request, id="1", method="shutdown", params={}))
                    for _ in range(10):
                        reply = peer.receive(10)
                        if reply.get("id") == "1":
                            self.assertTrue(reply["ok"], reply)
                            break
                    else:
                        self.fail("No shutdown acknowledgement")
                    self.assertEqual(peer.proc.wait(timeout=10), 0)
                finally:
                    peer.close(grace=0)
