"""Runtime JSONL v2. See the process examples in tests/test_jsonl_v2_process.py.

Run GAME --jsonl-api --jsonl-version 2. The first line has type=hello.
Requests carry protocol, id, session, epoch (decimal string), method and params.
Responses have type=result/error, ok and result/error. Events use type=event,
event, seq (decimal string), session and epoch, with payload fields at top level.
client.attach accepts host_capabilities and required_capabilities (string lists).
input.requested publishes input_id and kind. input.submit takes the input_id and
a typed value. A frame.present carries frame_id, layout_revision and
document_revision. frame.ack takes frame_id. display.snapshot returns nodes.
host.request carries request_id, operation and params. host.reply takes
request_id and result or error. For image.draw it takes upload instead, with
action begin (echo the upload declaration), put (offset, base64 data), commit
or cancel. Only the VM owner executes game instructions and installs pixels.
"""

from __future__ import annotations

import functools
import math
import os
import queue
import re
import sys
import threading
import time
import uuid

from .config1824 import boolean
from .console import Console
from .v2_history import DisplayHistoryConsole
from .data import GameData
from .errors import EraError
from .jsonl_api import JsonlSession, ProtocolError, _input_text
from .jsonl_v2_frames import CHUNK, FRAME_WINDOW, HISTORY_BYTES, SNAPSHOT_BYTES, Frames, LogHistory
from .jsonl_v2_input import HostInput, integer, keyboard_snapshot
from .jsonl_v2_transport import LINE, PENDING, RESERVE, SHUTDOWN_SECONDS, Stopped, Writer, encode, read_requests
from .program import Program
from .runtime import VM
from .v2_controls import CONTROL_METHODS, Controls
from .v2_debug import DebugVMMixin
from .v2_diagnostics import Diagnostics

PROTOCOL = "pyemuera.jsonl.2"
REQUIRED_HOST = {"font.measure", "viewport"}
HOST_TIMEOUT = 5.0
KEY_WAITS = ("key", "key_wait", "wait", "timed_wait")
METHODS = ("client.attach", "get_state", "shutdown", "get_variable", "get_range",
           "input.submit", "input.pointer", "input.key", "input.edit", "host.update", "host.reply",
           "display.snapshot", "display.history", "display.subscribe", "frame.ack",
           "asset.describe", "asset.read", "diagnostic.editor") + CONTROL_METHODS


class Transition(BaseException):
    """Leave the active ERB call stack after replying to an application action."""
    def __init__(self, action):
        self.action = action


class Sink:
    """The CLI stream projection has no recipient in GUI mode."""
    def write(self, s):
        return len(s)

    def flush(self):
        pass

    def isatty(self):
        return False


class GuiConsole(DisplayHistoryConsole):
    def __init__(self, owner):
        super().__init__(inputs=(), output=Sink(), no_wait=bool(owner.options.no_wait), layout="raw")
        self.owner = owner
        self.gui_html = True
        self.log_lines = LogHistory(maxlen=self.log_lines.maxlen)
        self.columns = owner.options.columns
        self.wait_kind = self.wait_default = None
        self.stop_message_skip = False
        self.configure_renderer("stream")
        self.refresh_requested = False

    def write(self, text, newline=False, **kwargs):
        super().write(text, newline, **kwargs)
        if newline and not self.skip_print:
            self.refresh_requested = True

    def gui_printed_html(self, index, **options):
        frames = self.owner.frames
        width, _ = self.owner.vm.host_adapter.client_size()
        return frames.document.printed_html(self, index, width, **frames.layout_options(), **options)

    def countdown_input(self, string, default, **kwargs):
        return self.input(string, default, countdown=True, **kwargs)

    @property
    def message_skip(self):
        return self.no_wait or self.owner.message_skip

    def input(self, string=False, default=None, *, kind=None, countdown=False, force=False, **kwargs):
        self.wait_default = default
        self.wait_kind = kind or ("string" if string else "integer")
        self.wait_timeout_ms = kwargs.get("timeout_ms")
        self.show_countdown = countdown
        self.stop_message_skip = force
        return super().input(string, default, kind=self.wait_kind, force=force, **kwargs)

    def _read_input_entry(self, deadline, one, any_key, kind=None):
        return self.owner.wait_input(self.wait_kind, self.wait_default, self.wait_timeout_ms, self.show_countdown,
                                     stop_message_skip=self.stop_message_skip)

    def timed_wait(self, milliseconds, force=False, *, skippable=True):
        if force and self.owner.message_skip:
            self.flush(force=True)
            self.wait_count += 1
            return
        super().timed_wait(milliseconds, force, skippable=skippable)

    def _wait_without_input(self):
        owner = self.owner
        owner.diagnostics.reset_loop(owner.vm.steps)
        owner.present()
        while True:
            interval = owner.frames.current.view["scene"].get("animation_timer_ms", 0)
            next_frame = owner.last_present + interval / 1000
            delay = min(0.05, max(0, next_frame - time.monotonic())) if interval else 0.05
            owner.pump(delay)
            if owner.resize_pending or (interval and time.monotonic() >= next_frame):
                owner.present()

    def set_redraw(self, value):
        super().set_redraw(value)
        if value & 2:
            self.owner.present()

    def gui_mousekey(self, interval):
        if interval > 86400000:
            raise EraError("Timed input budget (24 hours)", code="E_LIMIT")
        if self.current or self.log_current:
            self.write("", True)
        result, expired = self.owner.wait_input("mousekey", None, interval if interval > 0 else None)
        return (4,0,0,0,0) if expired else result

    def gui_await(self, milliseconds):
        self.owner.diagnostics.reset_loop(self.owner.vm.steps)
        self.owner.present()
        self.owner.publish_keyboard(pump=True)
        until = time.monotonic() + (0 if self.no_wait else milliseconds / 1000)
        while time.monotonic() < until:
            self.owner.pump(min(0.05, max(0, until-time.monotonic())))


class GuiVM(DebugVMMixin, VM):
    def _function_group(self, name, caller=None, op=None):
        bound = getattr(caller, 'bound_calls', None)
        if bound is not None and 'FORM' not in op and not op.endswith('F'):
            return bound.get(name)
        return super()._function_group(name, caller, op)

    def execute(self, frame, ins, pc):
        result = super().execute(frame, ins, pc)
        if ins.op in ("SETBGCOLOR", "SETBGCOLORBYNAME", "RESETBGCOLOR"):
            self.gui_session.background_changed()
        if self.console.refresh_requested:
            self.console.refresh_requested = False
            self.gui_session.refresh_running()
        return result

    def tick(self):
        super().tick()
        if not hasattr(self, "gui_session"):
            return
        if self.gui_session.diagnostics.loop_ms > 0:
            self.gui_session.diagnostics.check_loop(self)
        if not self.steps % 32:
            self.gui_session.pump(0)


def string_list(value, label):
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise ProtocolError("invalid_params", label + " must be an array of strings")
    return set(value)


def _tk_image_interval():
    # The interpreter setting is process-wide. Only a dedicated Tk child can
    # opt in, never the GUI process, a translation service or standalone JSONL.
    if (sys.platform == "linux" and sys.implementation.name == "pypy"
            and os.environ.get("PYEMUERA_TK_PARENT") == str(os.getppid())
            and hasattr(sys, "setswitchinterval") and hasattr(sys, "getswitchinterval")):
        os.environ.pop("PYEMUERA_TK_PARENT", None)
        interval = sys.getswitchinterval()
        if interval > 0.001:
            return interval
    return None


class Session:
    # Share v1's read-only Int64/variable rules. Calls run on the VM owner.
    _pure_ref = JsonlSession._pure_ref
    _variable = JsonlSession._variable
    _range = JsonlSession._range

    def __init__(self, options, writer):
        self.options, self.writer = options, writer
        self._normal_interval = _tk_image_interval()
        self._image_active = False
        self.session = str(uuid.uuid4())
        self.epoch = "1"
        self.seq = self.input_number = self.host_number = 0
        self.commands = queue.Queue(16)
        self.closing = threading.Event()
        self.phase = "detached"
        self.error = self.wait = self.vm = self.frames = None
        self.host_pending = self.delivery = None
        self.viewport = {}
        self.keyboard_state = None
        self.host_caps = set()
        self.asset_scope = "all"
        self.patch_view = False
        self.attached = self.rendering = self.resize_pending = False
        self.transition = None
        self.reload_modal = False
        self.timer_after_paint = self.deadline = None
        self.message_skip = False
        self.diagnostics = Diagnostics(self)

    def envelope(self, message_type, **fields):
        return dict(protocol=PROTOCOL, session=self.session, epoch=self.epoch, type=message_type, **fields)

    def event(self, name, **fields):
        self.seq += 1
        self.writer.send(self.envelope("event", event=name, seq=str(self.seq), **fields))

    def try_display_patch(self, patch):
        # The wire record includes the envelope, so a small record always fits.
        # Near the limit check the original payload exactly, before consuming seq.
        seq = self.seq + 1
        data = encode(self.envelope("event", event="display.patch", seq=str(seq), **patch))
        if len(data) >= LINE - 1024 and len(encode(patch)) >= LINE - 1024:
            return False
        self.seq = seq
        self.writer.send_encoded(data)
        return True

    def response(self, rid, result):
        return self.envelope("result", id=rid, ok=True, result=result)

    def failure(self, rid, code, message):
        return self.envelope("error", id=rid, ok=False, error={"code":code, "message":message})

    def validate(self, req):
        if isinstance(req, ProtocolError):
            raise req
        if not isinstance(req, dict) or not isinstance(req.get("id"), str) or not req["id"] or len(req["id"]) > 256:
            raise ProtocolError("invalid_request", "Expected a request object with a nonempty string id (max 256)")
        if req.get("protocol") != PROTOCOL:
            raise ProtocolError("protocol_mismatch", "Use " + PROTOCOL)
        if req.get("session") != self.session:
            raise ProtocolError("unknown_session", "Wrong session")
        if req.get("epoch") != self.epoch:
            raise ProtocolError("stale_epoch", "Request belongs to another epoch")
        if not isinstance(req.get("method"), str) or not isinstance(req.get("params", {}), dict):
            raise ProtocolError("invalid_request", "Expected method and an object for params")

    def handle(self, req):
        rid = req.get("id") if isinstance(req, dict) and isinstance(req.get("id"), str) and len(req["id"]) <= 256 else None
        try:
            self.validate(req)
            value = self.dispatch(req["method"], req.get("params", {}))
            self.writer.send(self.response(rid, value))
        except (ProtocolError, EraError) as exc:
            self.writer.send(self.failure(rid, exc.code, exc.message))
        except (TypeError, ValueError, KeyError, OverflowError) as exc:
            self.writer.send(self.failure(rid, "invalid_params", str(exc)))
        else:
            if self.transition is not None:
                action, candidate = self.transition
                self.transition = None
                if candidate is None:
                    raise Transition(action)
                self.finish_reload(candidate)

    def pump(self, timeout):
        if self.closing.is_set():
            raise Stopped()
        try:
            req = self.commands.get(timeout=timeout)
        except queue.Empty:
            return
        self.handle(req)

    def state(self):
        return {"phase":self.phase, "input":self.wait, "error":self.error,
                "frame_id":str(self.frames.number) if self.frames and self.frames.current else None}

    def dispatch(self, method, p):
        if method == "get_state":
            return self.state()
        if method == "client.attach":
            if self.attached:
                raise ProtocolError("already_attached", "Client already attached")
            caps = string_list(p.get("host_capabilities", []), "host_capabilities")
            needed = string_list(p.get("required_capabilities", []), "required_capabilities")
            missing = sorted((REQUIRED_HOST - caps) | (needed - set(self.methods())))
            if missing:
                raise ProtocolError("missing_capability", ", ".join(missing))
            scope = p.get("asset_scope", "all")
            if scope not in ("all", "viewport"):
                raise ProtocolError("invalid_params", "asset_scope must be all or viewport")
            patch_view = p.get("display_patch_view", False)
            if type(patch_view) is not bool:
                raise ProtocolError("invalid_params", "display_patch_view must be a boolean")
            self.asset_scope = scope
            self.patch_view = patch_view
            self.host_caps = caps
            self.attached = True
            self.phase = "starting"
            return self.state()
        if not self.attached:
            # An attach immediately starts play. Only inspect the startup
            # policy here. Leave enforcement to the host.
            if (method == "config.get" and p.get("scope", "main") == "main"
                    and p.get("key") == "AllowMultipleInstances"):
                from .cli import resolve_game
                from .v2_controls import Settings
                try:
                    root, _ = resolve_game(self.options.game)
                    return Settings(None, root=root, encoding=self.options.encoding).dispatch(method, p)
                except (OSError, RuntimeError) as exc:
                    raise ProtocolError("control_io", "Cannot read startup configuration") from exc
            raise ProtocolError("not_attached", "Attach before using game operations")
        if method == "diagnostic.editor":
            return self.diagnostics.editor(p)
        if method == "host.update":
            self.set_viewport(p)
            return self.viewport.copy()
        if method == "host.reply":
            h = self.host_pending
            if not h or h["id"] != p.get("request_id") or "reply" in h:
                raise ProtocolError("stale_host_request", "Unknown or consumed host request")
            if sum(key in p for key in ("upload","result","error")) != 1:
                raise ProtocolError("invalid_params", "Return exactly one host reply payload")
            if h["operation"] == "confirm" and "error" not in p:
                answer = p.get("result")
                if not isinstance(answer, dict) or answer.get("answer") not in ("yes", "no"):
                    raise ProtocolError("invalid_params", "Confirm requires an answer of yes or no")
            if "upload" in p:
                return self.upload_reply(h, p["upload"])
            if "revision" in h and "result" in p:
                raise ProtocolError("invalid_params", "Pixel results require a complete upload")
            h["reply"] = p
            return {"request_id":h["id"]}
        if method not in self.methods():
            raise ProtocolError("unknown_method", method)
        if not self.vm:
            raise ProtocolError("not_ready", "VM is not ready")
        if method in CONTROL_METHODS:
            return self.controls.dispatch(method, p)
        if method == "get_variable":
            return {"variable":self._variable(p)}
        if method == "get_range":
            return {"range":self._range(p)}
        if method == "frame.ack":
            result = self.frames.ack(p)
            self._sync_image_window()
            if self.timer_after_paint and self.timer_after_paint[0] == result["frame_id"]:
                self.deadline = time.monotonic() + self.timer_after_paint[1] / 1000
                self.timer_after_paint = None
            return result
        if method == "display.snapshot":
            return self.frames.snapshot(p)
        if method == "display.subscribe":
            enabled = p.get("enabled", True)
            if type(enabled) is not bool:
                raise ProtocolError("invalid_params", "enabled must be boolean")
            if "scroll_y" in p:
                top = p["scroll_y"]
                if top is not None:
                    top = integer(top, "scroll_y", 0, 2**31-1)
                self.resize_pending |= top != self.frames.scroll_y
                self.frames.scroll_y = top
            self.frames.subscribed = enabled
            return {"enabled":enabled}
        if method == "display.history":
            return self.frames.history(p)
        if method == "asset.read":
            return self.assets.read(p["asset_id"], p["asset_revision"], p["offset"], p["length"],
                                    compress="asset.zlib" in self.host_caps)
        if method == "asset.describe":
            return self.assets.describe(p["asset_id"], p.get("asset_revision"))
        if method in ("input.submit", "input.key", "input.pointer"):
            return self.input_event(method, p)
        if method == "input.edit":
            if not self.wait or p.get("input_id") != self.wait["input_id"]:
                raise ProtocolError("stale_input", "Input wait is no longer current")
            if not isinstance(p.get("text"), str):
                raise ProtocolError("invalid_params", "text must be a string")
            value = self.host_request("input.edit", {"text":p["text"]})
            return {"text":value["text"]}
        raise ProtocolError("unknown_method", method)

    def methods(self):
        return METHODS

    def set_viewport(self, p):
        update = dict(self.viewport)
        for key in ("width","height"):
            if key in p:
                if type(p[key]) is not int or not 0 < p[key] <= 65535:
                    raise ProtocolError("invalid_host_value", key)
                update[key] = p[key]
        if "dpi" in p:
            dpi = p["dpi"]
            if type(dpi) not in (int,float) or not math.isfinite(dpi) or not 0 < dpi <= 9600:
                raise ProtocolError("invalid_host_value", "dpi")
            update["dpi"] = dpi
        if "focused" in p:
            if type(p["focused"]) is not bool:
                raise ProtocolError("invalid_host_value", "focused")
            update["focused"] = p["focused"]
        if not {"width","height"}.issubset(update):
            raise ProtocolError("invalid_host_value", "Viewport width and height required")
        focus_changed = update.get("focused") != self.viewport.get("focused")
        states = keyboard_snapshot(p["keyboard_state"]) if "keyboard_state" in p else None
        if self.frames and (p.get("font_changed") is True or self.viewport.get("dpi") != update.get("dpi")):
            self.frames.document.invalidate_metrics()
        if states is not None or focus_changed:
            self.keyboard_state = states
            if self.vm:
                host = self.vm.host_adapter
                if focus_changed:
                    host.keys.clear()
                if focus_changed or host.visible_keys is None:
                    host.sync_keys()
        if any(self.viewport.get(k) != update.get(k) for k in ("width","height","dpi")) or p.get("font_changed") is True:
            self.resize_pending = True
        self.viewport = update

    def publish_keyboard(self, *, pump=False):
        if self.keyboard_state is None:
            return
        # The JSONL connection stays responsive during ERB execution and
        # sleeps. Native polls the window queue before AWAIT's sleep, then
        # leaves the keyboard snapshot unchanged until another poll.
        if pump:
            for _ in range(self.commands.qsize()):
                self.pump(0)
        self.vm.host_adapter.sync_keys()

    def host_pixels(self, operation, params, asset_id, revision_callback, width, height):
        declaration = dict(asset_id=asset_id, asset_revision=revision_callback(), width=width,
                           height=height, format="RGBA8", total_bytes=width*height*4)
        return self.host_request(operation, dict(params, upload=declaration), revision=revision_callback)

    def upload_reply(self, h, payload):
        from .v2_assets import PixelUpload
        if "revision" not in h or not isinstance(payload, dict):
            raise ProtocolError("invalid_params", "No pixel transfer expected")
        action = payload.get("action")
        declared = h["declaration"]
        transfer = h.get("transfer")
        try:
            if action == "begin":
                if transfer or any(type(payload.get(k)) is not type(v) or payload[k] != v
                                   for k, v in declared.items()):
                    raise ProtocolError("invalid_upload", "Transfer declaration does not match the host request")
                h["transfer"] = PixelUpload(h["id"], self.epoch, declared["asset_id"],
                                            declared["asset_revision"], declared["width"],
                                            declared["height"], declared["total_bytes"])
            elif action == "cancel":
                h["reply"] = {"error":"Host cancelled the pixel transfer"}
            elif not transfer:
                raise ProtocolError("invalid_upload", "Begin the transfer first")
            elif action == "put":
                received = transfer.put(h["id"], self.epoch, payload.get("offset"), payload.get("data"))
                return {"request_id":h["id"], "received_bytes":received}
            elif action == "commit":
                raw = transfer.commit(h["id"], self.epoch, declared["asset_id"], h["revision"]())
                h["reply"] = {"result":raw}
            else:
                raise ProtocolError("invalid_upload", "Unknown upload action")
        except EraError as exc:
            h["reply"] = {"error":exc.message}
            raise
        return {"request_id":h["id"], "action":action}

    def host_request(self, operation, params, *, revision=None):
        if operation not in self.host_caps:
            raise EraError("Host capability missing: "+operation, code="E_HOST_CAPABILITY")
        if self.host_pending:
            raise ProtocolError("host_busy", "Another host request is outstanding")
        self.host_number += 1
        h = self.host_pending = {"id":str(self.host_number), "operation":operation}
        if revision is not None:
            h.update(revision=revision, declaration=params["upload"])
        try:
            end = time.monotonic() + (HOST_TIMEOUT if revision is None else 30)
            self.event("host.request", request_id=h["id"], operation=operation, params=params)
            while "reply" not in h:
                if operation == "confirm":
                    self.pump(0.05)
                    continue
                left = end-time.monotonic()
                if left <= 0:
                    raise EraError("Host did not reply: "+operation, code="E_HOST_TIMEOUT")
                self.pump(min(0.05,left))
            if "error" in h["reply"]:
                raise EraError(str(h["reply"]["error"]), code="E_HOST_REPLY")
            result = h["reply"]["result"]
            if operation == "input.edit":
                if not isinstance(result,dict) or result.get("text") != params["text"]:
                    raise EraError("Host did not apply the requested text", code="E_HOST_REPLY")
                self.event("input.changed", input_id=self.wait["input_id"] if self.wait else None,
                           text=result["text"])
            return result
        finally:
            if "transfer" in h:
                h["transfer"].cancel()
            self.host_pending = None

    def _sync_image_window(self):
        # Let the pipe threads run while the GUI can be waiting for pixels.
        # Only the owner changes this hint, after a present or a validated ACK.
        # Do not move the VM's command checkpoints or wait for a reader here.
        if self._normal_interval is None:
            return
        active = self.frames is not None and any(
            record.image_update for record in self.frames.pending.values())
        if active != self._image_active:
            sys.setswitchinterval(0.001 if active else self._normal_interval)
            self._image_active = active

    def present(self):
        self.rendering = True
        try:
            self.resize_pending = False
            self.frames.present()
            self._sync_image_window()
            self.last_present = time.monotonic()
            self.last_line = self.vm.console.log_lines.generation
        finally:
            self.rendering = False

    def refresh_running(self):
        console = self.vm.console
        if (self.phase == "running" and self.auto_redraw() and self.last_line != console.log_lines.generation
                and time.monotonic() - self.last_present >= self.frame_interval):
            self.present()

    def auto_redraw(self):
        if self.vm.console._redraw & 1:
            return True
        frame = self.frames.current
        return frame and frame.view["scroll_y"] < frame.view["content_height"] - frame.view["height"]

    def background_changed(self):
        if not self.auto_redraw():
            return
        remaining = self.last_background + 0.2 - time.monotonic()
        if remaining > 0:
            while (left := self.last_background + 0.2 - time.monotonic()) > 0:
                self.pump(min(left, 0.05))
            self.publish_keyboard(pump=True)
        self.present()
        self.last_background = time.monotonic()

    def publish_wait(self, kind, default, deadline=None, timeout_ms=None):
        self.present()
        self.input_number += 1
        self.wait = {"input_id": str(self.input_number), "kind":kind,
                     "default":str(default) if isinstance(default, int) else default}
        self.deadline = deadline
        # v24 setTimer runs at the end of the first paint. The host acknowledges
        # exactly that frame after its layout, assets and pixels have been drawn.
        self.timer_after_paint = ((self.frames.current.view["frame_id"], timeout_ms)
                                  if timeout_ms is not None else None)
        self.delivery = None
        self.phase = "input"
        self.event("input.requested", **self.wait)

    def wait_input(self, kind, default, timeout_ms, show_countdown=False, *, stop_message_skip=False):
        console = self.vm.console
        if self.message_skip and kind in KEY_WAITS and not stop_message_skip:
            self.present()
            return "", False
        # Native clears MesSkip when its automatic continuation reaches a
        # value input or an explicit stop such as FORCEWAIT.
        self.message_skip = False
        if show_countdown and timeout_ms:
            console.gui_write_single(f"残り {timeout_ms // 100 / 10:g}")
        self.publish_wait(kind, default, timeout_ms=timeout_ms)
        next_update = None
        while self.delivery is None:
            deadline = self.deadline
            if deadline is not None and time.monotonic() >= deadline:
                if show_countdown and timeout_ms:
                    console.clear_lines(1)
                self.event("input.expired", input_id=self.wait["input_id"])
                self.wait = None
                self.phase = "running"
                self.diagnostics.reset_loop(self.vm.steps)
                self.publish_keyboard()
                return "", True
            delay = 0.05 if deadline is None else min(0.05, max(0, deadline-time.monotonic()))
            if show_countdown and timeout_ms and deadline is not None and next_update is None:
                next_update = deadline - timeout_ms / 1000 + .1
            interval = self.frames.current.view["scene"].get("animation_timer_ms", 0)
            animate = interval > 0 and timeout_ms is None
            if animate:
                delay = min(delay, max(0, self.last_present + interval/1000 - time.monotonic()))
            self.pump(delay)
            now = time.monotonic()
            if not self.wait:
                continue
            # A slow paint may skip countdown ticks. Keep pumping input and
            # expiry instead of blocking inside present() on a full frame window.
            if timeout_ms is not None and self.frames.current.view["frame_id"] in self.frames.pending:
                continue
            countdown_paint = False
            if next_update is not None and deadline is not None and next_update <= now < deadline:
                console.clear_lines(1)
                remaining = int((deadline - now) * 10)
                console.gui_write_single(f"残り {remaining / 10:g}")
                next_update = now + .1
                countdown_paint = self.auto_redraw()
            if self.resize_pending or countdown_paint or (animate and now - self.last_present >= interval/1000):
                self.present()
        self.diagnostics.reset_loop(self.vm.steps)
        self.publish_keyboard()
        return self.delivery, False

    def input_event(self, method, p):
        wait = self.wait
        host = self.vm.host_adapter
        if method == "input.key" and "input_id" not in p:
            host.key(p)
            return {"accepted":False}
        if not wait or p.get("input_id") != wait["input_id"]:
            raise ProtocolError("stale_input", "Input wait is no longer current")
        if self.deadline is not None and time.monotonic() >= self.deadline:
            raise ProtocolError("stale_input", "Input deadline has elapsed")
        kind = wait["kind"]
        if method == "input.pointer":
            frame = self.frames.current.view
            if self.rendering or self.resize_pending or (p.get("frame_id"), p.get("layout_revision")) != (frame["frame_id"],frame["layout_revision"]):
                raise ProtocolError("stale_layout", "Pointer belongs to another layout")
            if not boolean(self.vm.data.config.get("マウスを使用する", "YES")):
                return {"accepted":False}
            x, y = host.coordinates(p)
            host.mouse = x,y
            from .graphics_scene import hit_test
            mapped = hit_test(self.vm, x, y, self.viewport["height"])
            if kind == "mousekey":
                result = host.primitive_pointer(p, mapped)
                return self.accept(result) if result is not None else {"accepted":False}
            if mapped >= 0:
                return {"accepted":False}
            if p.get("action") != "down" or p.get("button") not in (1, 3):
                return {"accepted":False}
            scroll = integer(p.get("scroll_y",frame["scroll_y"]),"scroll_y",0,2**31-1)
            hit = self.frames.document.hit_test(x,y,scroll)
            if p["button"] == 3:
                if kind in KEY_WAITS and (not hit or hit.get("value") is None):
                    return self.accept("", message_skip=True)
                return {"accepted":False}
            if not hit:
                return {"accepted":False}
            value = hit.get("value")
            if value is None:
                return {"accepted":False}
            value_type = hit["value_type"]
            if kind.endswith("integer") and value_type != "integer":
                # Only HTML can have a string spelling as well as an Int64.
                if "integer_value" not in hit:
                    return {"accepted":False}
                value, value_type = hit["integer_value"], "integer"
            if kind.endswith("string"):
                value_type = "string"
            value = {"type": value_type, "value": value}
        elif method == "input.key":
            vk = host.key(p)
            if not p["down"]:
                return {"accepted":False}
            if kind == "mousekey":
                keydata = integer(p.get("keydata",vk), "keydata", 0,2**31-1)
                return self.accept((3,vk,keydata,0,0))
            if kind not in KEY_WAITS:
                return {"accepted":False}
            return self.accept("", message_skip=vk == 27)
        else:
            if kind == "mousekey":
                raise ProtocolError("invalid_input","Use input.pointer or input.key for this wait")
            value = p.get("value")
        if isinstance(value,dict) and value.get("type") == "integer":
            number = value.get("value")
            if not isinstance(number,str) or (number and not re.fullmatch(r"[+-]?[0-9]{1,20}",number)):
                raise ProtocolError("invalid_input","Int64 values use decimal strings")
        text = _input_text(value, kind, wait["default"])
        if (text == "" and kind in ("timed_integer", "timed_one_integer")
                and (self.deadline is not None or self.timer_after_paint)):
            return {"accepted":False}
        skip = p.get("message_skip", False) if method == "input.submit" else False
        if type(skip) is not bool:
            raise ProtocolError("invalid_params", "message_skip must be boolean")
        return self.accept(text, message_skip=skip)

    def accept(self, value, *, message_skip=False):
        wait = self.wait
        self.message_skip = message_skip
        self.timer_after_paint = None
        self.delivery = value
        self.wait = None
        self.phase = "running"
        self.event("input.accepted", input_id=wait["input_id"])
        return {"accepted":True, "phase":"running"}

    def init_vm(self):
        from .cli import resolve_game

        opt = self.options
        root, single = resolve_game(opt.game)
        if not any(p.is_dir() and p.name.upper() == "CSV" for p in root.iterdir()):
            raise EraError("csv folder was not found",code="E_NO_CSV")
        self.diagnostics.initialize(root, opt.encoding)
        program = Program(root,opt.encoding,opt.debug,single)
        program.strict_uncalled_guard = opt.entry is None
        data = GameData(root,opt.encoding)
        console = GuiConsole(self)
        # GETLINESTR can be folded while GuiVM is still loading arguments.
        document = self.measurement_document(data.config)
        console.rule_text_width = document.text_width
        kwargs = {} if opt.expression_backend is None else {"expression_backend":opt.expression_backend}
        self.vm = GuiVM(program,data,console,opt.seed,opt.max_steps,opt.max_frames,**kwargs)
        self.vm.gui_session = self
        self.diagnostics.loop_ms = int(data.config.get("InfiniteLoopAlertTime", 5000)) if "confirm" in self.host_caps else 0
        self.vm.host_adapter = HostInput(self)
        self.vm.host_adapter.sync_keys()
        self.vm.graphics_enabled = True
        console.ui = self.vm.ui
        self.vm.saves.format = opt.save_format or "json"
        self.vm.saves.native_rng = opt.native_rng or "source"
        self.vm.saves.allow_rng_reseed = opt.allow_rng_reseed
        self.controls = Controls(self)
        self.init_frames(document)

    def measurement_document(self, config):
        from .v2_display import DisplayDocument

        document = DisplayDocument(lambda text,style:self.host_request("font.measure", {"text":text,"style":style}))
        if "font.language" in self.host_caps:
            document.font_language = config.get("内部で使用する東アジア言語", "JAPANESE")
        return document

    def init_frames(self, document=None):
        from .v2_assets import AssetStore

        self.assets = AssetStore(viewport_only=self.asset_scope == "viewport")
        if document is None:
            document = self.measurement_document(self.vm.data.config)
        document.resolve_element = functools.partial(self.assets.resolve_element,self.vm)
        self.vm.console.rule_text_width = document.text_width
        self.frames = Frames(self,self.assets,document)
        self.frames.patch_view = self.patch_view
        self.frames.asset_deltas = (self.patch_view and self.assets.viewport_only
                                    and "asset.delta" in self.host_caps)
        self.vm.console.configure_history(int(self.vm.data.config.get("履歴ログの行数", 5000)))
        self.last_present = time.monotonic()
        self.last_line = self.vm.console.log_lines.generation
        self.last_background = 0
        self.frame_interval = 1 / max(1, int(self.vm.data.config.get("FPS", 5)))

    def control_transition(self, action, paths):
        candidate = None
        if action.startswith("reload_"):
            if self.reload_modal:
                raise ProtocolError("action_unavailable", "Finish the active reload first")
            from .jsonl_v2_reload import prepare
            candidate = prepare(self.vm, self.options, action, paths, Sink())
        self.transition = action, candidate
        return {"action":action, "next_epoch":str(int(self.epoch) + (action != "exit"))}

    def begin_epoch(self, action):
        self.epoch = str(int(self.epoch)+1)
        self.phase = "starting"
        self.wait = self.delivery = self.host_pending = self.error = None
        self.timer_after_paint = self.deadline = None
        self.message_skip = False
        self.reload_modal = self.resize_pending = False
        self.frames = None
        self._sync_image_window()
        self.vm.host_adapter.keys.clear()
        self.vm.host_adapter.sync_keys()
        self.event("state.changed", phase=self.phase, reason=action)

    def finish_reload(self, candidate):
        from .jsonl_v2_reload import install
        kind, default, deadline = self.wait["kind"], self.wait["default"], self.deadline
        unstarted_ms = self.timer_after_paint[1] if self.timer_after_paint else None
        self.begin_epoch("reload")
        install(self.vm, candidate)
        self.init_frames()
        self.reload_modal = True
        try:
            self.vm.console.print_temporary_line("再読み込み完了")
            self.wait_input("key_wait", None, None)
        finally:
            self.reload_modal = False
        self.vm.console.write(" ", True)
        self.publish_wait(kind, default, deadline, unstarted_ms)

    def play(self, action):
        if action == "exit":
            self.wait = self.delivery = None
            self.phase = "exited"
            return "app_exit"
        if action == "reboot":
            self.vm = None
            if self.options.analysis:
                self.diagnostics.analyze(self.options)
                self.phase = "exited"
                return "analysis_complete"
            self.init_vm()
        else:
            from .graphics_memory import bitmap_slots
            self.vm.reset()
            bitmap_slots(self.vm).clear()
            self.vm.console = GuiConsole(self)
            self.vm.ui.update(color=self.vm.default_color, style=0, redraw=1,
                              font=self.vm.data.config.get("フォント名", "ＭＳ ゴシック"))
            self.vm.console.ui = self.vm.ui
            self.init_frames()
        self.phase = "running"
        self.diagnostics.reset_loop(self.vm.steps)
        self.event("state.changed", phase=self.phase)
        self.vm.run(self.options.entry if action == "reboot" else None)
        self.present()
        self.phase = "exited"
        return "normal"

    def run(self):
        try:
            while not self.attached:
                self.pump(0.05)
            action = "reboot"
            while True:
                try:
                    try:
                        reason = self.play(action)
                    except Exception as exc:
                        self.phase = "error"
                        self.error = exc.as_dict() if isinstance(exc, EraError) else {
                            "code":getattr(exc,"code","E_INTERNAL"), "message":str(exc)}
                        sound = None if self.error["code"] == "E_INITIALIZATION_STOPPED" else "hand"
                        self.event("diagnostic", severity="error", sound=sound, **self.error)
                        reason = "game_error"
                    self.event("session.ended", phase=self.phase, reason=reason, error=self.error)
                    while True:
                        self.pump(0.05)
                except Transition as change:
                    action = change.action
                    if action != "exit":
                        self.begin_epoch(action)
        except Stopped:
            pass
        finally:
            if self._image_active:
                sys.setswitchinterval(self._normal_interval)
                self._image_active = False


def serve(options, *, stdin=None, stdout=None, interrupts=None):
    stdin = sys.stdin if stdin is None else stdin
    stdout = sys.stdout if stdout is None else stdout
    writer = Writer(stdout.fileno())
    session = Session(options, writer)
    inbox = queue.Queue(8)
    reader = threading.Thread(target=read_requests, args=(stdin.fileno(),inbox,session.closing), daemon=True)
    owner = threading.Thread(target=session.run, name="jsonl-v2-vm", daemon=True)
    limits = {"max_line_bytes":LINE, "asset_chunk_bytes":CHUNK, "pending_bytes":PENDING,
              "control_reserve_bytes":RESERVE, "unacked_frames":FRAME_WINDOW, "snapshot_bytes":SNAPSHOT_BYTES,
              "history_bytes":HISTORY_BYTES, "asset_pin_bytes":128*1024*1024,
              "upload_bytes":128*1024*1024, "upload_timeout_ms":30000,
              "host_timeout_ms":int(HOST_TIMEOUT*1000), "shutdown_ms":int(SHUTDOWN_SECONDS*1000)}
    from .graphics_draw import image_backend
    writer.send(session.envelope("hello", capabilities=session.methods(), image_backend=image_backend(),
                                 required_host_capabilities=sorted(REQUIRED_HOST),
                                 limits=limits))
    owner.start()
    reader.start()
    rid = None
    reason = "disconnect"
    try:
        while not writer.failed.is_set():
            try:
                req = inbox.get(timeout=0.05)
            except queue.Empty:
                continue
            if isinstance(req, EOFError):
                reason = "eof"
                break
            if isinstance(req,dict) and req.get("method") == "shutdown":
                try:
                    session.validate(req)
                except ProtocolError:
                    pass
                else:
                    rid, reason = req["id"], "shutdown"
                    break
            try:
                session.commands.put_nowait(req)
            except queue.Full:
                reason = "request_queue_full"
                break
    except KeyboardInterrupt:
        reason = "interrupt"
        if interrupts:
            interrupts.begin_shutdown("jsonl_v2")
    finally:
        session.closing.set()
        # Stop the producer before taking the terminal sequence number. A writer
        # blocked on a full data budget is woken by finish, not joined indefinitely.
        owner.join(0.15)
        final = []
        if rid is not None:
            final.append(session.response(rid, {"phase":"closed","reason":reason}))
        if session.phase not in ("exited","error"):
            final.append(session.envelope("event", event="session.ended", seq=str(session.seq+1),
                                          phase="closed", reason=reason))
        writer.finish(final)
        writer.thread.join(SHUTDOWN_SECONDS/2)
    return 130 if reason == "interrupt" else int(session.error is not None or reason == "request_queue_full")

