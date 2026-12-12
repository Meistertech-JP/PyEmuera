"""Translation settings through mapped Tk controls, real JSONL processes and loopback HTTP."""
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

from reference_gui_support import create_tk_root
from tools.reference_gui.wire import BUNDLED_PROFILES, Pipe, ROOT, default_engine, engine_command


class MemoryKeys:
    def __init__(self):
        self.entries = {}

    def read(self, name):
        return self.entries.get(name)

    def replace(self, name, expected, new):
        if self.read(name) != expected:
            raise ValueError("Changed")
        self.entries[name] = new


class DialogTest(unittest.TestCase):
    def setUp(self):
        import gc
        gc.collect()
        self.root = create_tk_root(self)
        from tools.reference_gui import credentials
        from tools.reference_gui.menus import GameClient

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.engine_path = Path(os.environ.get("PYEMUERA_TEST_PYZ") or default_engine(ROOT)).resolve()
        allowed = ("SystemRoot", "SystemDrive", "WINDIR", "TEMP", "TMP", "TMPDIR", "DISPLAY", "XAUTHORITY",
                   "TCL_LIBRARY", "TK_LIBRARY", "LD_LIBRARY_PATH", "HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA")
        env = {k: os.environ[k] for k in allowed if k in os.environ}
        env.update(PATH=str(Path(sys.executable).parent), PYEMUERA_CONFIG_HOME=str(self.folder/"prefs"),
                   HTTP_PROXY="http://127.0.0.1:1", HTTPS_PROXY="http://127.0.0.1:1", NO_PROXY="127.0.0.1")
        self.patch(patch.dict(os.environ, env, clear=True))
        self.store = MemoryKeys()
        self.patch(patch.object(credentials, "_WindowsEnvironment", return_value=self.store))
        if os.name == "posix":
            self.store = credentials.credential_store()
        self.game = self.folder / "game"
        for name in ("ERB", "CSV", "debug"):
            (self.game/name).mkdir(parents=True)
        (self.game/"ERB/Main.ERB").write_text("@MAIN\nPRINTL Hello\nINPUT\nQUIT\n", encoding="utf-8-sig")
        (self.game/"emuera.config").write_bytes(b"")
        (self.game/"macro.txt").write_bytes(b"")
        (self.game/"debug/keep.txt").write_bytes(b"fixture")
        self.original = self.files()
        self.requests = []
        self.require_key = None
        test = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def reply(self, payload):
                authorized = (self.headers.get("Authorization") ==
                              ("Bearer " + test.require_key if test.require_key else None))
                test.requests.append((self.path, authorized))
                data = json.dumps(payload if authorized else {"error": {"code": "auth"}}).encode()
                self.send_response(200 if authorized else 401)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                self.reply({"data": [{"id": model} for model in ("plamo-2-translate", "plamo-3-translate-2b", "chat-local")]})

            def do_POST(self):
                payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                if self.path == "/v1/completions":
                    raw = payload.get("prompt", "")
                    test.raw_contract = ((raw.startswith("<|plamo:tag|>") and payload.get("stop") ==
                                          ["<|plamo:tag|>", "<|plamo:bos|>"]) or
                                         (raw.startswith("<|plamo:op|>") and payload.get("stop") == ["<|plamo:op|>"]))
                    choice = {"text": "Translated"}
                else:
                    test.system_prompt = payload["messages"][0]["content"]
                    choice = {"message": {"content": "Translated"}}
                self.reply({"choices": [dict(choice, finish_reason="stop")]})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.addCleanup(self.server.server_close)
        threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": .02}, daemon=True).start()
        self.addCleanup(self.server.shutdown)
        self.url = f"http://127.0.0.1:{self.server.server_port}/v1"
        self.runtime = Pipe(engine_command(self.engine_path) + [str(self.game), "--entry", "MAIN",
                                                                "--jsonl-api", "--jsonl-version", "2"])
        self.addCleanup(self.runtime.close)
        self.app = GameClient(self.root, self.runtime, game=self.game, engine=self.engine_path)
        self.addCleanup(self.app.stop_translation)
        self.until(lambda: self.app.input and self.app.frame and self.app.menubar)
        self.open_settings()

    def patch(self, obj):
        value = obj.start()
        self.addCleanup(obj.stop)
        return value

    def files(self):
        return {p.relative_to(self.game): p.read_bytes() for p in self.game.rglob("*") if p.is_file()}

    def until(self, predicate):
        end = time.monotonic() + 15
        while time.monotonic() < end:
            self.root.update()
            if predicate():
                return
            time.sleep(.008)
        self.fail("Timed out waiting for a Tk/service checkpoint")

    def open_settings(self):
        self.app.translation_menu.invoke(0)
        self.d = self.app.translation_dialog_window
        self.until(lambda: self.d.winfo_ismapped() and self.d.peer is None)

    def select(self, field, value):
        widget = self.d.rows[field][1]
        widget.set(value)
        widget.event_generate("<<ComboboxSelected>>")
        self.root.update()

    def engine(self, name):
        self.select("engine", self.d.t(name))

    def run_action(self, name):
        self.d.buttons[name].invoke()
        self.until(lambda: self.d.peer is None)
        return self.d.status.get()

    def snap(self, name, widget=None):
        """The Windows evidence runner captures this specific mapped widget."""

    def choose_file(self, action, path):
        picker = "askopenfilename" if action == "import" else "asksaveasfilename"
        with patch("tkinter.filedialog." + picker, return_value=str(path)):
            return self.run_action(action)

    def confirm_save(self, agree):
        with patch("tkinter.messagebox.askyesno", return_value=agree) as question:
            self.run_action("save")
            question.assert_called_once()

    def test_default_engines_and_official_profiles(self):
        self.assertEqual((self.app.ui_language, self.d.title()), ("ja", "翻訳設定"))
        self.assertIsNone(self.app.translation)
        self.assertFalse(self.requests)
        self.assertFalse(self.d.path.exists())
        self.assertEqual(len(self.d.rows["engine"][1]["values"]), 6)
        for engine, transport, url in (("deepl_free", "deepl", "https://api-free.deepl.com"),
                                       ("deepl_pro", "deepl", "https://api.deepl.com"),
                                       ("openai", "openai_chat", "https://api.openai.com/v1")):
            self.engine(engine)
            self.assertEqual(self.d.rows["model"][1].winfo_ismapped(), transport != "deepl")
            self.assertEqual(self.run_action("save"), self.d.t("saved"))
            profile = json.loads(self.d.path.read_bytes())["profile"]
            self.assertEqual((profile["transport"], profile["base_url"]), (transport, url))
        self.assertFalse(self.requests)
        self.assertIsNone(self.app.translation)

    def test_plamo3_output_limit_and_saved_preset(self):
        self.engine("plamo")
        profile = self.d.profile("save")
        self.assertEqual(profile["max_tokens"], 1024)
        old_profile = dict(profile, max_tokens=192, target_lang="fr")
        self.d.path.parent.mkdir(parents=True)
        saved = json.dumps({"engine": "plamo", "profile": old_profile})
        self.d.path.write_text(saved, encoding="utf-8")
        self.d.destroy()
        self.app.translation_draft = None
        self.open_settings()
        self.assertEqual(self.d.profile("save")["max_tokens"], 1024)
        self.assertEqual(self.d.value("target"), "fr")
        self.assertEqual(self.d.path.read_text(encoding="utf-8"), saved)
        external = self.folder / "external.json"
        external.write_text(json.dumps(old_profile), encoding="utf-8")
        self.choose_file("import", external)
        self.assertEqual(self.d.profile("save")["max_tokens"], 192)
        self.d.path.write_text('{"engine":"plamo","profile":[]}', encoding="utf-8")
        self.d.destroy()
        self.app.translation_draft = None
        self.open_settings()
        self.assertEqual(self.d.status.get(), self.d.t("restore_error"))
        from tools.reference_gui.translation_labels import error_text
        self.assertIn("出力上限", error_text("ja", "truncated"))
        self.assertIn("output limit", error_text("en", "truncated"))

    def test_plamo_models_probe_and_raw_translation(self):
        self.engine("plamo")
        self.d.fields["url"].set(self.url)
        self.assertEqual(self.run_action("probe"), self.d.t("connected"))
        self.assertEqual(tuple(self.d.rows["model"][1]["values"]), ("plamo-2-translate", "plamo-3-translate-2b", "chat-local"))
        self.snap("plamo-ja")
        self.snap("model-list-ja", self.d.rows["model"][1])
        self.select("variant", self.d.t("raw2"))
        self.assertEqual(self.d.value("url"), self.url)
        self.assertEqual(self.run_action("enable"), self.d.t("enabled"))
        self.until(lambda: "Translated" in self.app.transcript.get())
        self.assertTrue(self.raw_contract)
        self.assertEqual(self.run_action("disable"), self.d.t("disabled"))
        self.select("variant", self.d.t("raw3"))
        self.assertEqual(self.run_action("enable"), self.d.t("enabled"))
        self.until(lambda: "Translated" in self.app.transcript.get())
        self.assertTrue(self.raw_contract)
        self.assertIn(("/v1/completions", True), self.requests)

    def test_generic_models_language_and_errors(self):
        self.engine("lm_studio")
        self.d.fields["url"].set(self.url)
        self.assertEqual(self.run_action("probe"), self.d.t("missing"))
        self.select("model", "chat-local")
        self.d.fields["prompt"].set("From {source_lang} to {target_lang}")
        self.assertEqual(self.run_action("enable"), self.d.t("enabled"))
        self.until(lambda: self.app.transcript.get())
        self.assertEqual(self.system_prompt, "From ja to en")
        self.run_action("disable")
        self.engine("compatible")
        self.d.fields["url"].set(self.url)
        self.select("model", "manual-model")
        self.assertEqual(self.run_action("probe"), self.d.t("missing"))
        self.require_key = "synthetic"
        self.assertIn("(auth)", self.run_action("probe"))
        self.require_key = None
        self.d.fields["url"].set("invalid")
        self.assertIn("(invalid_profile)", self.run_action("probe"))
        self.d.fields["url"].set(self.url)
        self.select("model", "chat-local")
        product = self.app.menubar.nametowidget(self.app.menubar.entrycget("PyEmuera", "menu"))
        languages = product.nametowidget(product.entrycget(0, "menu"))
        languages.invoke("English")
        self.root.update()
        self.assertEqual((self.d.title(), self.d.value("model")), ("Translation settings", "chat-local"))
        self.assertEqual(self.run_action("probe"), self.d.t("connected"))
        self.snap("compatible-en")
        self.assertTrue(self.app.input)

    @unittest.skipUnless(os.name in {"nt", "posix"}, "User credential persistence")
    def test_scoped_credentials_and_overwrite_confirmation(self):
        self.engine("compatible")
        self.d.fields["url"].set(self.url)
        self.select("model", "chat-local")
        name = self.d.key_var
        self.require_key = "synthetic-existing"
        self.store.replace(name, None, self.require_key)
        self.select("auth", self.d.t("keep"))
        self.assertEqual(self.run_action("probe"), self.d.t("connected"))
        self.select("auth", self.d.t("once"))
        self.require_key = "synthetic-temporary"
        self.d.password.insert(0, self.require_key)
        self.assertEqual(self.run_action("probe"), self.d.t("connected"))
        self.assertEqual(self.store.read(name), "synthetic-existing")
        self.select("auth", self.d.t("store"))
        self.confirm_save(False)
        self.assertFalse(self.d.path.exists())
        self.assertEqual(self.store.read(name), "synthetic-existing")
        self.confirm_save(True)
        self.assertEqual(self.store.read(name), self.require_key)
        self.assertFalse(self.require_key.encode() in self.d.path.read_bytes())
        self.d.fields["url"].set(self.url + "/other")
        self.assertTrue(self.d.key_var != name)
        self.assertEqual((self.d.password.get(), self.d.mode()), ("", "none"))
        self.require_key = None
        self.assertEqual(self.run_action("probe"), self.d.t("connected"))
        self.assertTrue(all(valid for _, valid in self.requests))

    def test_profile_round_trip_and_game_file_separation(self):
        # The file picker returns filesystem paths. A bundled profile can
        # also be a zipfile.Path inside the executable.
        source = self.folder / "local-plamo3.json"
        source.write_bytes((BUNDLED_PROFILES / source.name).read_bytes())
        self.assertEqual(self.choose_file("import", source), self.d.t("imported"))
        self.assertEqual(self.run_action("save"), self.d.t("saved"))
        out = self.folder / "export.json"
        self.assertEqual(self.choose_file("export", out), self.d.t("exported"))
        self.assertEqual(json.loads(out.read_bytes()), json.loads(source.read_bytes()))
        self.d.buttons["close"].invoke()
        self.app.translation_draft = None
        self.open_settings()
        self.assertEqual(self.d.value("model"), "plamo-3-translate-2b")
        self.assertEqual(self.d.engine, "plamo")
        self.assertEqual(self.files(), self.original)
        self.assertEqual(self.requests, [])
        self.assertIsNone(self.app.translation)
