"""Headless reference GUI translation setup, using synthetic credentials only."""
import json
import os
import queue
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from tools.reference_gui import __main__ as launcher
from tools.reference_gui import wire


class SetupCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.engine = Path(os.environ.get("PYEMUERA_TEST_PYZ") or wire.default_engine(wire.ROOT)).resolve()
        # Do not inspect machine credentials. Only keep what the test Python needs to start.
        self.environment = {k: os.environ[k] for k in ("SystemRoot", "PATH", "TEMP", "TMP", "TMPDIR") if k in os.environ}
        self.environment.update(PYEMUERA_CONFIG_HOME=str(self.folder / "prefs"),
                                deepl_AUTH_key="fake-inherited-deepl", OpenAi_Api_Key="fake-inherited-openai",
                                LOCAL_TEST_KEY="fake-local", HTTP_PROXY="http://127.0.0.1:9", NO_PROXY="127.0.0.1")
        env_patch = patch.object(os, "environ", self.environment)
        env_patch.start()
        self.addCleanup(env_patch.stop)
        self.choose = Mock(return_value="fake-selected")
        credentials = SimpleNamespace(choose_key=self.choose)
        module_name = "tools.reference_gui.credentials"
        if module_name in sys.modules:
            self.addCleanup(sys.modules.__setitem__, module_name, sys.modules[module_name])
        else:
            self.addCleanup(sys.modules.pop, module_name)
        sys.modules[module_name] = credentials

    def profile(self, filename="openai.json", **changes):
        profile = json.loads((wire.BUNDLED_PROFILES / filename).read_text(encoding="utf-8"))
        profile.update(changes)
        path = self.folder / filename
        path.write_text(json.dumps(profile), encoding="utf-8")
        return path


class ProfileEnvironmentTest(SetupCase):
    def test_reserved_credentials_require_matching_official_https_endpoint(self):
        for changes in (
            {"base_url":"http://api.openai.com/v1"}, {"base_url":"https://api.openai.com:8443"},
            {"base_url":"https://api.openai.com.example.test/v1"}, {"base_url":"https://api.openai.com@example.test"},
            {"base_url":"http://127.0.0.1:9000", "api_key_env":"oPeNaI_ApI_kEy"},
            {"base_url":"https://api-free.deepl.com", "transport":"deepl", "api_key_env":"oPeNaI_ApI_kEy"},
            {"api_key_env":"DeEpL_AuTh_KeY"}, {"transport":"deepl"},
        ):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                wire.translation_settings(None, self.profile(**changes))
        self.choose.assert_not_called()

    def test_official_custom_name_is_used_for_chooser_profile_and_child_only(self):
        path = self.profile(api_key_env="OPENAI_WORK_KEY")
        self.environment["openai_work_key"] = "fake-old"
        profile, env = wire.translation_settings("parent", path)
        self.choose.assert_called_once_with("parent", "OpenAI", "OPENAI_WORK_KEY")
        self.assertEqual(profile["api_key_env"], "OPENAI_WORK_KEY")
        self.assertEqual(env["OPENAI_WORK_KEY"], "fake-selected")
        self.assertNotIn("openai_work_key", env)
        self.assertFalse(wire.CLOUD_KEYS.intersection(name.upper() for name in env))
        self.assertNotIn("OPENAI_WORK_KEY", self.environment)
        self.assertNotIn("fake-selected", json.dumps(profile))

    def test_custom_and_local_profiles_keep_their_own_auth_settings(self):
        path = self.profile(base_url="https://custom.example.test/v1", api_key_env="LOCAL_TEST_KEY")
        for p in (path, wire.BUNDLED_PROFILES / "local-plamo3.json"):
            profile, env = wire.translation_settings("parent", p, {"LOCAL_TEST_KEY"})
            self.assertEqual(profile, json.loads(p.read_text(encoding="utf-8")))
            if p == path:
                self.assertEqual(env["LOCAL_TEST_KEY"], "fake-local")
            else:
                self.assertNotIn("LOCAL_TEST_KEY", env)
            self.assertFalse(wire.CLOUD_KEYS.intersection(name.upper() for name in env))
        self.choose.assert_not_called()

    def test_default_pipe_child_cannot_see_either_standard_key(self):
        script = ("import json,os; print(json.dumps({'present': "
                  "[n for n in os.environ if n.upper() in ('OPENAI_API_KEY','DEEPL_AUTH_KEY')]}))")
        peer = wire.Pipe([sys.executable, "-B", "-S", "-c", script])
        self.addCleanup(peer.close)
        self.assertEqual(peer.receive(5), {"present":[]})

    def test_stdio_with_profile_does_not_import_tk_or_request_credentials(self):
        with patch.dict(sys.modules, {"tkinter": None}), patch.object(launcher, "Pipe") as pipe, \
                patch.object(launcher, "relay") as relay:
            pipe.return_value.proc.wait.return_value = 0
            launcher.main([str(self.folder), "--stdio", "--translation-profile", str(self.profile())])
        pipe.assert_called_once()
        relay.assert_called_once_with(pipe.return_value)
        self.choose.assert_not_called()


class MenuSetupTest(SetupCase):
    def setUp(self):
        super().setUp()
        try:
            from tools.reference_gui import client
        except ModuleNotFoundError as exc:
            if exc.name not in ("tkinter", "_tkinter"):
                raise
            self.skipTest("Tk module required for menu bindings (no display needed)")
        self.client = client
        app = self.app = client.Client.__new__(client.Client)
        app.root = Mock()
        app.runtime = Mock()
        app.engine = self.engine
        app.closed = app.runtime_failed = app.translation_enabled = False
        app.translation_credential_names = set()
        app.translation = app.change_profile_id = app.translation_generation = None
        app.next_id = 0
        app.status, app.transcript, app.translation_pane, app.translation_menu = Mock(), Mock(), Mock(), Mock()
        app.ui_language = "ja"
        from tools.reference_gui.ui_settings import DEFAULTS
        app.gui_settings = dict(DEFAULTS, translation_visible=True, translation_detached=False)
        app.translation_text_widget = Mock()
        app.host = Mock()
        app.host.selection.resolve.return_value = ("Test Sans", True)
        app.translation_split, app.translation_slot = Mock(), Mock()
        app.translation_split.panes.return_value = ()
        app.display_area = Mock()
        app.display_area.cget.return_value = Mock(__str__=lambda obj: "400")
        app._was_enabled = app.translation_visible = app.translation_detached = False
        app.translation_window = None
        app.translated = {}
        app.update_hover = Mock()
        app.session, app.epoch = "game", "1"
        app.input, app.frame = {"input_id":"1"}, {"frame_id":"1"}
        app.frames = []
        app.nodes = {"n":{"node_id":"n", "node_revision":"1", "type":"text", "text":"Open"}}
        app.visible = ["n"]
        self.addCleanup(app.stop_translation)

    def test_normal_game_installs_translation_menu_with_hidden_pane(self):
        from tools.reference_gui.menus import GameClient
        root = Mock()
        root.bindtags.return_value = ()
        root.winfo_children.return_value = []
        with patch.object(self.client, "tk") as widgets, patch.object(self.client, "ttk"), \
                patch("tools.reference_gui.main_input.ttk"), \
                patch.object(self.client, "TkHost"), patch.object(self.client, "Tooltip"), \
                patch.object(self.client, "DiagnosticPanel"), \
                patch.object(GameClient, "install_menubar") as install, \
                patch.object(self.client, "Pipe") as pipe:
            self.client.TkHost.return_value.selection.resolve.return_value = ("Test Sans", True)
            self.client.ttk.Frame.return_value.cget.return_value = 0
            app = GameClient(root, Mock(), game=self.folder)
        widgets.Menu.return_value.add_cascade.assert_called_once_with(label="翻訳", menu=app.translation_menu)
        install.assert_called_once_with(widgets.Menu.return_value)
        app.translation_pane.grid_remove.assert_called_once()
        pipe.assert_not_called()

    def test_normal_menu_routes_both_providers_and_replaces_worker(self):
        app = self.app
        bar, submenu = Mock(), Mock()
        with patch.object(self.client.tk, "Menu", side_effect=[bar, submenu]):
            app.add_translation_menu()
        bar.add_cascade.assert_called_once_with(label="翻訳", menu=submenu)
        actions = {c.kwargs["label"]: c.kwargs["command"] for c in submenu.add_command.call_args_list if "label" in c.kwargs}
        self.assertEqual(list(actions), ["翻訳設定…", "翻訳を有効にする"])
        # Layout commands are constructed once. Their language and state
        # are applied by entryconfigure, including after every profile swap.
        self.assertEqual(submenu.add_command.call_count, 6)
        workers = []
        def launch(command, *, env):
            if workers:
                workers[-1].close.assert_called_once()
            self.assertEqual(command, wire.engine_command(app.engine) + ["--translation-jsonl"])
            expected = "DEEPL_AUTH_KEY" if not workers else "OPENAI_API_KEY"
            self.assertEqual({k: v for k, v in env.items() if k.upper() in wire.CLOUD_KEYS}, {expected:"fake-selected"})
            peer = Mock()
            workers.append(peer)
            return peer
        with patch.object(self.client, "Pipe", side_effect=launch):
            for label, env_name in (("DeepL Free","DEEPL_AUTH_KEY"), ("OpenAI","OPENAI_API_KEY")):
                filename = "deepl-free.json" if label == "DeepL Free" else "openai.json"
                self.assertTrue(app.switch_profile(wire.BUNDLED_PROFILES / filename))
                self.choose.assert_called_with(app.root, label, env_name)
                self.assertFalse(app.translated)
                self.assertIsNone(app.translation_generation)
                setup = app.translation.send.call_args.args[0]
                self.assertEqual(setup["params"]["profile"]["api_key_env"], env_name)
                self.assertNotIn("fake-selected", json.dumps(setup))
                app.on_translation({"type":"hello", "profile_generation":"0"})
                app.on_translation({"id":setup["id"], "ok":True, "result":{"profile_generation":"1"}})
                target = setup["params"]["profile"].get("target_lang", "en")
                app.host.selection.resolve.assert_called_with("", target)
                self.assertEqual(app.translation_text_widget.configure.call_args.kwargs["font"][0], "Test Sans")
                observe = app.translation.send.call_args.args[0]
                self.assertEqual((observe["method"], observe["params"]["nodes"]), ("observe", list(app.nodes.values())))
                app.translated["old"] = object()
            pane = app.translation_pane
            actions["翻訳を有効にする"]()
            pane.grid_remove.assert_called()
            self.assertFalse(app.translated)
            actions["翻訳を有効にする"]()
            self.assertIs(app.translation, workers[-1])
            self.assertIs(app.translation_pane, pane)
            pane.grid.assert_called()
            with self.assertRaises(ValueError):
                app.translate("configure", {"profile":{}})
        app.stop_translation()
        app.stop_translation()
        for worker in workers:
            worker.close.assert_called_once()

    def test_cancellation_and_rejected_host_leave_current_overlay_and_worker_intact(self):
        app = self.app
        app.translation = original = Mock()
        app.translation_generation = "5"
        app.translation_enabled = True
        app.translated["current"] = "keep"
        self.choose.return_value = None
        with patch.object(self.client, "Pipe") as pipe:
            self.assertFalse(app.switch_profile(self.profile()))
            self.assertFalse(app.switch_profile(self.profile(base_url="https://untrusted.example.test/v1")))
        pipe.assert_not_called()
        original.close.assert_not_called()
        self.assertIs(app.translation, original)
        self.assertEqual((app.translation_generation, app.translation_enabled, app.translated), ("5", True, {"current":"keep"}))
        app.transcript.set.assert_not_called()

    def test_cli_profile_uses_same_setup_and_cancel_keeps_game_running(self):
        import tkinter as tk
        from tools.reference_gui import menus
        path = self.profile(api_key_env="OPENAI_WORK_KEY")
        self.choose.return_value = None
        self.app.root.after_idle.side_effect = lambda f, *args: f(*args)
        with patch.object(tk, "Tk", return_value=self.app.root), patch.object(launcher, "Pipe") as runtime, \
                patch.object(menus, "GameClient", return_value=self.app) as game:
            launcher.main([str(self.folder), "--translation-profile", str(path), "--engine", str(self.app.engine)])
        game.assert_called_once_with(self.app.root, runtime.return_value, game=self.folder.resolve(), engine=self.app.engine)
        self.choose.assert_called_once_with(self.app.root, "OpenAI", "OPENAI_WORK_KEY")
        self.app.root.mainloop.assert_called_once()
        runtime.return_value.close.assert_called_once()

    def test_worker_uses_the_validated_snapshot_after_credential_selection(self):
        path = self.profile()
        def choose(parent, label, env_name):
            path.write_text(json.dumps({"api_key_env":env_name, "base_url":"https://untrusted.example.test"}),
                            encoding="utf-8")
            return "fake-selected"
        self.choose.side_effect = choose
        with patch.object(self.client, "Pipe") as pipe:
            self.assertTrue(self.app.switch_profile(path))
        sent = pipe.return_value.send.call_args.args[0]
        self.assertEqual(sent["params"]["profile"]["base_url"], "https://api.openai.com/v1")
        self.assertNotIn("fake-selected", json.dumps(sent))
        self.assertNotIn(str(path), pipe.call_args.args[0])

    def test_late_result_from_replaced_worker_cannot_repopulate_overlay(self):
        app = self.app
        old = app.translation = Mock()
        old.incoming = queue.Queue()
        old.incoming.put({"event":"translation.result"})
        old.error = None
        app.runtime.incoming = queue.Queue()
        app.runtime.incoming.put({})
        app.runtime.error = None
        # A modal callback can replace the worker while the Tk poll loop is dispatching.
        app.handle = lambda _: app.switch_profile(wire.BUNDLED_PROFILES / "deepl-free.json")
        app.on_translation = Mock()
        with patch.object(self.client, "Pipe"):
            app.poll()
        app.on_translation.assert_not_called()
        old.close.assert_called_once()
        self.assertFalse(app.translated)

    def test_live_worker_uses_loopback_custom_provider_and_reobserves_current_frame(self):
        requests = []
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass
            def do_POST(self):
                requests.append((self.path, self.headers.get("Authorization")))
                self.rfile.read(int(self.headers["Content-Length"]))
                body = b'{"choices":[{"finish_reason":"stop","message":{"content":"Opened"}}]}'
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
        server = HTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval":.02}, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join, 1)
        self.addCleanup(server.shutdown)
        path = self.profile(base_url=f"http://127.0.0.1:{server.server_port}/v1", api_key_env="LOCAL_TEST_KEY")
        self.assertTrue(self.app.switch_profile(path))
        peer = self.app.translation
        while not self.app.translated:
            self.app.on_translation(peer.receive(5))
        self.assertEqual(requests, [("/v1/chat/completions", "Bearer fake-local")])
        self.assertEqual(self.app.translation_text("n","text"), "Opened")
        self.app.stop_translation()
        self.assertEqual(peer.proc.returncode, 0)
        self.assertFalse(any(t.is_alive() for t in peer.threads))
        self.choose.assert_not_called()
