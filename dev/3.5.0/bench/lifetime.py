"""P6 lifetime probe. Use a fresh output directory for each run.

python -B -S lifetime.py CANDIDATE.pyz OUT1 [--height 760]
python -B -S lifetime.py CANDIDATE.pyz OUT2 --battle GAME --route BUTTONS.json [--fit-map]
python -B -S lifetime.py CANDIDATE.pyz OUT3 --tests REPOSITORY/tests
Linux: run inside Xvfb, adding --isolated-display "$DISPLAY".
A private route lists button-map IDs for one round trip, starting and
ending with the same ID. The final ID is verified, not clicked.
Use a sufficiently large virtual screen. Size overrides are explicit lab
conditions, and do not verify startup geometry. Keep all outputs private.
The tests mode needs the source tree, including the two A08 inventories.
events.jsonl contains checkpoint data even on failure. Read summary.json
for warm trends, cache use and resize interventions after a complete run.
"""
from __future__ import annotations

import argparse
from collections import Counter
from contextlib import contextmanager
import gc
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import sys
import tempfile
import time
import weakref
from types import SimpleNamespace

from lifetime_metrics import isolate, live, process, retained, trends


def require(ok, detail):
    if not ok:
        raise AssertionError(detail)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def fingerprint(game):
    return {p.relative_to(game).as_posix(): sha(p) for p in sorted(game.rglob("*")) if p.is_file()}


def record(kind, **fields):
    with (out / "events.jsonl").open("a", encoding="utf-8") as f:
        print(json.dumps(dict(event=kind, seconds=round(time.monotonic()-start, 3), **fields)), file=f)


def window_class():
    from tools.reference_gui.menus import GameClient

    class Window(GameClient):
        def __init__(self, *a, **kw):
            self.counts = Counter()
            self.high = Counter()
            self.failures = []
            self.click_reply = None
            self.click_id = None
            self.previous = {}
            self.button_cache = {}
            self.workers = []
            self.service_status = {}
            self.status_id = None
            super().__init__(*a, **kw)
            self.initial_images = set(self.root.image_names())
            self.window_refs = (weakref.ref(self), weakref.ref(self.root))

        def apply_geometry(self, result):
            cfg = {i["key"]: i["active"] for i in result["items"]}
            super().apply_geometry(result)
            record("geometry", config=[cfg["WindowX"], cfg["WindowY"], cfg["LineHeight"]],
                   requested=[self.root.winfo_reqwidth(), self.root.winfo_reqheight()],
                   screen=[self.root.winfo_screenwidth(), self.root.winfo_screenheight()],
                   maximum=self.root.maxsize(), actual=self.root.winfo_geometry())

        def resized(self):
            if not args.height:
                return
            self.root.geometry(f"{self.root.winfo_width()}x{args.height}")
            self.wait(lambda: self.input and not self.frames and self.viewport_job is None
                      and self.canvas.winfo_height() == self.viewport_size[1]
                      and self.root.winfo_height() == args.height, "fixed test height")
            record("resized", view=self.viewport_size, geometry=self.root.winfo_geometry())

        def handle(self, msg):
            if self.click_id and msg.get("id") == self.click_id:
                self.click_reply = msg
            if msg.get("event") == "frame.present":
                self.counts["presents"] += 1
            if msg.get("event") == "diagnostic" and msg.get("severity") != "warning":
                self.failures.append(msg.get("code", "diagnostic"))
            previous = self.epoch
            super().handle(msg)
            if previous and previous != self.epoch:
                released = retained(self)
                record("epoch", epoch=self.epoch, reason=msg.get("reason"), tk=released)
                require(not any(released[k] for k in ("owned", "raw_bytes", "photo_bytes", "assets",
                                                       "translated", "transcript_chars")), released)

        def on_translation(self, msg):
            if msg.get("ok") is False or msg.get("event") == "translation.failed":
                self.failures.append(msg.get("error", "translation"))
            if msg.get("event") == "translation.result":
                self.counts["results"] += 1
                self.counts["cache_hits"] += int(msg["cached"])
            if self.status_id and msg.get("id") == self.status_id:
                self.service_status = msg["result"]
            super().on_translation(msg)
            self.high["translated"] = max(self.high["translated"], len(self.translated))
            self.high["transcript_chars"] = max(self.high["transcript_chars"], len(self.transcript.get()))

        def connect(self, profile):
            require(self.switch_profile(profile), "Translation startup")
            self.workers.append(self.translation)
            self.wait(lambda: self.translation_generation is not None, "translation setup")

        def request(self, method, params=None, *a, **kw):
            super().request(method, params, *a, **kw)
            if method == "frame.ack":
                self.counts["acks"] += 1
            if method == "asset.read":
                self.counts["reads"] += 1

        def render(self, frame, snapshot, raw=None):
            super().render(frame, snapshot, raw)
            self.counts["renders"] += 1
            pc, ac = self.photo_cache, self.asset_cache
            displayed = set(self.pictures.images.values())
            cached = {photo for photo, cost in pc.items.values()}
            names = set(self.root.image_names()) - self.initial_images
            require(pc.owned == displayed | cached, "Unreferenced retained photo")
            require(names == {str(im) for im in pc.owned}, "Unexpected Tcl photo set")
            require(pc.bytes <= pc.limit and len(pc.items) <= pc.max_entries and ac.bytes <= ac.limit,
                    "File cache exceeded capacity")
            dynamic = {k: rev for k, rev in self.assets if k.startswith("g:")}
            if dynamic and dynamic != self.previous:
                self.counts["dynamic_frames"] += 1
            self.previous = dynamic
            self.high |= Counter(**retained(self), images=len(names), displayed=len(displayed),
                                 asset_bytes=sum(len(data) for _, data in self.assets.values()))

        def wait(self, ready, label, *, disconnected=False):
            until = time.monotonic() + args.timeout
            while time.monotonic() < until:
                self.root.update()
                require(not self.failures and not self.runtime_failed, (label, self.failures))
                if ready():
                    return
                require(disconnected or (not self.diagnostics.ended and self.runtime.proc.poll() is None),
                        (label, self.end_reason, self.runtime.proc.poll()))
                time.sleep(.002)
            raise TimeoutError((label, self.phase, self.epoch, self.frame.get("frame_id"),
                                len(self.pending), self.status.get()[:120]))

        def sample(self, stage):
            before = process(os.getpid())
            gc.collect()
            row = dict(stage=stage, gui_before_gc=before, gui=process(os.getpid()), runtime=process(self.runtime.proc.pid),
                       view=self.viewport_size, geometry=self.root.winfo_geometry(),
                       tk=live(self), epoch=self.epoch, counts=dict(self.counts), high=dict(self.high))
            if self.translation:
                self.service_status = {}
                self.status_id = self.translate("get_status", {})
                self.wait(lambda: self.service_status, "translation service counters")
                state = self.service_status
                record("service", stage=stage, **state)
                require(state["cache_entries"] <= state["cache_limit"] and state["queued"] == 0
                        and state["busy_workers"] == 0 and not state["last_error"], state)
                row["translation"] = process(self.translation.proc.pid)
            require(self.counts["renders"] == self.counts["acks"] == self.counts["presents"], self.counts)
            record("sample", **row)
            print(stage, self.counts["renders"], row["gui"]["rss"], row["runtime"]["rss"], flush=True)
            return row
    return Window


@contextmanager
def session(game, name):
    import tkinter as tk
    from tools.reference_gui import diagnostics
    from tools.reference_gui.wire import engine_command, Pipe

    diagnostics.sound = lambda *args: None  # disconnect notification on the isolated desktop
    root = tk.Tk()
    runtime = app = None
    try:
        record("start", name=name, gui=process(os.getpid()), tk=root.tk.call("info", "patchlevel"),
               initial_images=len(root.image_names()))
        command = engine_command(engine) + [str(game), "--jsonl-api", "--jsonl-version", "2", "--seed", "350"]
        if name == "load":
            command.append("--debug")
        runtime = Pipe(command)
        app = window_class()(root, runtime, game=game, engine=engine)
        root.report_callback_exception = lambda typ, exc, tb: app.failures.append((typ.__name__, str(exc)))
        app.wait(lambda: app.input and app.frame and not app.frames, "first wait")
        require(root.winfo_ismapped() and app.canvas.winfo_ismapped(), "Tk canvas not mapped")
        record("limits", photo_bytes=app.photo_cache.limit, photo_items=app.photo_cache.max_entries,
               raw_bytes=app.asset_cache.limit)
        yield app
    finally:
        try:
            if app:
                app.close()
            else:
                root.destroy()
        finally:
            if runtime:
                runtime.close()
            if app:
                for peer in app.workers:
                    if peer.proc.poll() is None:
                        record("emergency_cleanup", pid=peer.proc.pid)
                        peer.close(grace=0)
        if app:
            record("closed", name=name, tk=retained(app), counts=dict(app.counts), high=dict(app.high),
                   translators=[dict(pid=p.proc.pid, code=p.proc.poll()) for p in app.workers],
                   pid=runtime.proc.pid, code=runtime.proc.poll(), errors=app.failures)
    require(not app.failures and app.closed, app.failures)
    require(not app.photo_cache.owned and not app.photo_cache.items and not app.asset_cache.items
            and not app.host.fonts and app.pictures is None, "Retained after Tk destroy")
    require(not any(t.is_alive() for t in runtime.threads), "Pipe still running")
    for index, peer in enumerate(app.workers):
        require(not any(t.is_alive() for t in peer.threads), "Translator pipe still running")
        verify_exit(peer, name == "fault" and index == 0)
    verify_exit(runtime, name == "fault")


def verify_exit(peer, abnormal):
    code = peer.proc.poll()
    require(code is not None and bool(code) == abnormal, (peer.proc.pid, code, abnormal))
    require(peer.proc.stdout.closed and peer.proc.stdin.closed, "Pipe left open")


def button(app, target):
    """Read the current published RGBA hit map. Coordinates are viewport-relative."""
    from tools.reference_gui.pictures import key
    if not app.input or app.input["kind"] != "mousekey" or app.frames or not app.pictures.map:
        return None
    token = (app.epoch, app.frame["frame_id"], target)
    if token in app.button_cache:
        return app.button_cache[token]
    app.button_cache.clear()
    app.button_cache[token] = None
    meta, data = app.assets[key(app.pictures.map)]
    width, height = meta["width"], meta["height"]
    color = target.to_bytes(3, "big") + b"\xff"
    offset = data.find(color)
    while offset >= 0:
        if offset % 4 == 0:
            y, x = divmod(offset // 4, width)
            y += app.viewport_size[1] - height
            if 0 <= y < app.canvas.winfo_height() and x < app.canvas.winfo_width():
                app.button_cache[token] = SimpleNamespace(x=x, y=y)
                return app.button_cache[token]
        offset = data.find(color, offset+1)
    return None


def battle():
    game = out / "battle"
    game.mkdir()
    for folder in ("ERB", "CSV", "resources"):
        shutil.copytree(args.battle / folder, game / folder)
    shutil.copyfile(args.battle / "emuera.config", game / "emuera.config")
    route = json.loads(args.route.read_text(encoding="utf-8-sig"))
    require(isinstance(route, list) and len(route) >= 3 and route[0] == route[-1]
            and all(type(i) is int and 0 <= i < 2**24 for i in route), "Round trip required")
    record("battle", files=fingerprint(game), route=route)
    with session(game, "battle") as app:
        require(app.pictures.map, "Expected a button map")
        from tools.reference_gui.pictures import key
        meta = app.assets[key(app.pictures.map)][0]
        height = app.canvas.winfo_height()
        if height < meta["height"]:
            record("clipped", view=app.viewport_size, map_height=meta["height"])
            if not args.fit_map:
                raise RuntimeError("Clipped button map. Use --fit-map for a separate resized run")
            root = app.root
            need = root.winfo_height() + meta["height"] - height
            root.maxsize(max(root.maxsize()[0], root.winfo_width()), max(root.maxsize()[1], need))
            root.geometry(f"{root.winfo_width()}x{need}")
            app.wait(lambda: app.viewport_size[1] >= meta["height"] and not app.frames and app.input,
                     "resized viewport")
            record("resized", view=app.viewport_size, geometry=root.winfo_geometry())
        app.sample("battle.start")
        for lap in range(args.laps + 1):
            before = app.counts["dynamic_frames"]
            for target, following in zip(route, route[1:]):
                app.wait(lambda: button(app, target), f"button {target}")
                for attempt in range(12):
                    old = app.input["input_id"]
                    old_frame = app.frame["frame_id"]
                    app.click_reply = None
                    app.pointer(button(app, target))
                    app.click_id = str(app.next_id)
                    app.wait(lambda: app.click_reply, "pointer result")
                    if app.click_reply.get("result", {}).get("accepted"):
                        break
                    code = app.click_reply.get("error", {}).get("code")
                    require(code in ("stale_input", "stale_layout"), app.click_reply)
                    record("retry", target=target, reason=code)
                    app.wait(lambda: app.input and app.input["input_id"] != old and button(app, target),
                             "fresh mouse wait")
                else:
                    raise AssertionError("No accepted click")
                app.wait(lambda: app.input and app.input["input_id"] != old
                         and app.frame["frame_id"] != old_frame and button(app, following),
                         f"button {target} -> {following}")
                record("button", target=target, following=following, frame=app.frame["frame_id"])
            require(app.counts["dynamic_frames"] - before >= len(route)-1, "No dynamic battle")
            app.sample("battle.warm" if not lap else f"battle.{lap}")
        return app.window_refs


def load(name):
    from lifetime_load import create_game, dialogs, reload_and_reboot, responder, send, translated
    game = out / name
    create_game(game)
    record("fixture", name=name, files=fingerprint(game))
    with responder(game / "profile.json") as profile, session(game, name) as app:
        app.resized()
        app.connect(profile)
        translated(app, 0)
        app.sample(name + ".start")
        if name == "fault":
            worker = app.translation
            worker.proc.kill()
            app.wait(lambda: app.translation is None, "translation EOF")
            require(not app.translated and not app.transcript.get(), "Dead worker transcript")
            verify_exit(worker, True)
            old = app.input["input_id"]
            app.entry_text.set("1")
            app.submit()
            app.wait(lambda: app.input and app.input["input_id"] != old and not app.frames, "input after EOF")
            app.connect(profile)
            translated(app, 1)
            app.sample("fault.recovered")
            app.runtime.proc.kill()
            app.wait(lambda: app.translation is None and app.runtime.error and app.poll_job is None,
                     "runtime EOF", disconnected=True)
            verify_exit(app.workers[-1], False)
            return app.window_refs

        for lap in range(args.laps + 1):
            number = lap * (args.steps + 1)
            for _ in range(args.steps):
                number += 1
                send(app, number)
            app.sample(f"history.{lap}")
            refs = dialogs(app)
            gc.collect()
            require(not any(ref() for ref in refs), "Destroyed widget retained")
            reload_and_reboot(app, number + 1)
            app.resized()
            app.wait(lambda: not app.pending and not app.errbacks and not app.frames, "drain")
            app.sample("load.warm" if not lap else f"load.{lap}")
        require(app.counts["dynamic_frames"] >= (args.laps+1)*args.steps, "Dynamic frame count")
        require(app.counts["cache_hits"], "No translation cache hits")
        service = app.service_status
        if number >= service["cache_limit"]:
            require(service["cache_entries"] == service["cache_limit"], "Missing translation saturation")
        return app.window_refs


def existing_tests():
    import unittest

    sys.path.insert(1, str(args.tests))
    os.environ["PYEMUERA_TEST_PYZ"] = str(engine)
    import host_probe_controls_process
    host_probe_controls_process.work_dir = lambda: out
    names = [
        "test_reference_gui_photo_retention", "test_reference_gui_translation",
        "test_350_translation_settings", "test_350_settings", "test_translation_service",
        "host_probe_controls_process.PublicControls.test_reload_files_folder_and_all_read_new_erb_at_preserved_wait",
    ]
    suite = unittest.defaultTestLoader.loadTestsFromNames(names)
    with (out / "tests.log").open("x", encoding="utf-8") as log:
        result = unittest.TextTestRunner(stream=log, verbosity=2).run(suite)
    record("tests", run=result.testsRun, errors=len(result.errors), failures=len(result.failures),
           skipped=len(result.skipped), files={n: sha(args.tests / (n.split(".")[0]+".py")) for n in names})
    require(result.wasSuccessful() and not result.skipped, "See tests.log")


def released(name, refs):
    gc.collect()
    gc.collect()
    alive = [ref() is not None for ref in refs]
    record("released", name=name, gui=process(os.getpid()), client_alive=alive[0], root_alive=alive[1])
    require(not any(alive), "GUI retained after collection")


def summarize():
    events = [json.loads(line) for line in (out / "events.jsonl").read_text("utf-8").splitlines()]
    series = trends(events)
    rises = [group + "." + k for group, data in series.items() for k, row in data.items()
             if row["rising_each_round"]]
    cache = [r["cache_entries"] for r in events if r["event"] == "service"]
    summary = dict(environment=events[0], trends=series, rising_each_round=rises,
                   translation_cache_max=max(cache, default=None),
                   conditions=[r for r in events if r["event"] in ("clipped", "resized", "limits")],
                   outcomes=[r for r in events if r["event"] in ("tests", "closed", "released")])
    (out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    if rises:
        print("Review sustained increases", rises)
    require(not any(k.endswith((".gdi", ".images", ".owned", ".widgets", ".commands", ".pending",
                                ".timers", ".variables", ".tk_fonts")) for k in rises), rises)


def main():
    global args, out, engine, start
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("engine", type=Path)
    parser.add_argument("out", type=Path)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--tests", type=Path, help="run existing tests only, from the indicated tests directory")
    parser.add_argument("--isolated-display")
    modes.add_argument("--battle", type=Path)
    parser.add_argument("--fit-map", action="store_true", help="resize clipped battle window for this probe")
    parser.add_argument("--route", type=Path)
    parser.add_argument("--height", type=int, help="fix generated workload window height after each boot")
    parser.add_argument("--steps", type=int, default=52)
    parser.add_argument("--laps", type=int, default=5, help="measured rounds after warmup")
    parser.add_argument("--timeout", type=float, default=90, help="seconds per checkpoint")
    args = parser.parse_args()
    if bool(args.battle) != bool(args.route) or (args.fit_map and not args.battle):
        parser.error("--battle and --route are used together, optionally with --fit-map")
    if args.laps < 1 or args.steps < 1 or args.timeout <= 0 or (args.laps+1)*(args.steps+1) > 65535:
        parser.error("Use positive test parameters and at most 65535 generated inputs")
    start = time.monotonic()
    engine, out = args.engine.resolve(strict=True), args.out.resolve()
    if args.tests:
        args.tests = args.tests.resolve(strict=True)
    if args.battle:
        args.battle = args.battle.resolve(strict=True)
        args.route = args.route.resolve(strict=True)
        if out.is_relative_to(args.battle):
            parser.error("Use a destination outside the game")
    out.mkdir(parents=True)
    os.chdir(out)
    for name in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "XDG_CONFIG_HOME",
                 "PYEMUERA_CONFIG_HOME", "TEMP", "TMP", "TMPDIR"):
        os.environ[name] = str(out)
    tempfile.tempdir = str(out)
    os.environ["PYTHONHASHSEED"] = "350"
    desktop = isolate(args.isolated_display)
    sys.path.insert(0, str(engine))
    from tools.reference_gui.wire import default_engine
    require(default_engine(out) == engine, "Candidate GUI did not load")
    digest = sha(engine)
    record("environment", desktop=desktop, python=sys.version, os=platform.platform(),
           candidate=digest, pid=os.getpid(), time_utc=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
           scripts={path.name: sha(path) for path in Path(__file__).resolve().parent.glob("lifetime*.py")},
           options={k: str(v) if isinstance(v, Path) else v for k, v in vars(args).items()})
    if args.tests:
        existing_tests()
    elif args.battle:
        released("battle", battle())
    else:
        released("load", load("load"))
        released("fault", load("fault"))
    require(sha(engine) == digest, "Candidate changed during run")
    summarize()


if __name__ == "__main__":
    main()
