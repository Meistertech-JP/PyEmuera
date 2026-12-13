"""Configuration, application actions, and debug services for a JSONL v2 game session.

Create Controls after the session creates its VM. Dispatch CONTROL_METHODS on the VM
owner thread. The session implements control_transition(action, paths) to advance the
epoch or resume an input wait. Selected paths are validated absolute Path objects.
Ordinary configuration saves take effect on the next VM initialization.
"""
from __future__ import annotations

import codecs
import os
from pathlib import Path
import tempfile

from . import __version__, config1824
from .default_title import version_text
from .errors import EraError
from .jsonl_api import ProtocolError
from .source_encoding import decode_source
from .text import read_text

CONTROL_METHODS = ("config.describe", "config.get", "config.set", "app.state", "app.actions", "app.invoke",
                   "debug.describe", "debug.inspect", "debug.invoke")

DEBUG_ITEMS = (
    ("DebugShowWindow", "起動時にデバッグウインドウを表示する", "bool", "YES"),
    ("DebugWindowTopMost", "デバッグウインドウを最前面に表示する", "bool", "YES"),
    ("DebugSetWindowPos", "デバッグウィンドウ位置を指定する", "bool", "NO"),
    ("DebugWindowWidth", "デバッグウィンドウ幅", "int", "400"),
    ("DebugWindowHeight", "デバッグウィンドウ高さ", "int", "300"),
    ("DebugWindowPosX", "デバッグウィンドウ位置X", "int", "0"),
    ("DebugWindowPosY", "デバッグウィンドウ位置Y", "int", "0"),
)
# ConfigData has six additional file-only rows which ConfigDialog cannot edit.
FILE_ONLY = {"SkipFrame", "ChangeMasterNameIfDebug", "LastKey", "CompatiDRAWLINE",
             "AllowLongInputByMouse", "SystemIgnoreStringSet"}
MAIN = {r[0]: r for r in config1824.ITEMS if r[0] not in FILE_ONLY}
DEBUG = {r[0]: r for r in DEBUG_ITEMS}
BOUNDS = {
    "WindowX": (128, 5000), "WindowY": (128, 5000), "MaxLog": (500, 1000000),
    "PrintCPerLine": (1, 100), "PrintCLength": (1, 100), "FontSize": (8, 144),
    "LineHeight": (8, 144), "FPS": (1, 240), "ScrollHeight": (1, 10),
    "InfiniteLoopAlertTime": (0, 100000), "SaveDataNos": (20, 80),
    "WindowPosX": (0, 10000), "WindowPosY": (0, 10000), "DisplayWarningLevel": (0, 3),
    **{k: (0, 10000) for k in ("DebugWindowWidth", "DebugWindowHeight", "DebugWindowPosX", "DebugWindowPosY")},
}


def inside(root, value):
    if not isinstance(value, str) or not value or "\0" in value:
        raise ProtocolError("invalid_path", "Expected a game path")
    candidate = Path(value)
    if any(":" in part or part.rstrip(" .") != part or Path(part).is_reserved()
           for part in candidate.parts if part not in (candidate.anchor, ".", "..")):
        raise ProtocolError("invalid_path", "Unsupported game path")
    try:
        path = (root / candidate).resolve()
    except (OSError, RuntimeError, ValueError) as exc:
        raise ProtocolError("invalid_path", "Cannot resolve game path") from exc
    if not path.is_relative_to(root) or path == root:
        raise ProtocolError("invalid_path", "Path leaves the game directory")
    return path


def atomic_write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
        try:
            stream.write(data)
            stream.flush()
            stream.close()
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)


def config_file(root, relative, encoding):
    path = inside(root, relative)
    if not path.exists():
        return path, "", encoding if encoding != "auto" else "cp932", b""
    data = path.read_bytes()
    if encoding == "auto":
        text, codec = decode_source(data)
    else:
        try:
            text, codec = data.decode(encoding).lstrip("\ufeff"), encoding
        except (UnicodeError, LookupError) as exc:
            raise ProtocolError("config_encoding", "Cannot decode configuration") from exc
    for bom, name in ((codecs.BOM_UTF32_LE, "utf-32-le"), (codecs.BOM_UTF32_BE, "utf-32-be"),
                      (codecs.BOM_UTF8, "utf-8"), (codecs.BOM_UTF16_LE, "utf-16-le"),
                      (codecs.BOM_UTF16_BE, "utf-16-be")):
        if data.startswith(bom):
            return path, text, name, bom
    return path, text, codec, b""


def native_value(row, raw):
    kind = row[2]
    if kind == "bool":
        return config1824.boolean(raw)
    if kind == "int":
        return int(raw)
    if kind == "Color":
        return [int(part) for part in raw.split(",")]
    return raw


def serialization(row, value, current):
    key, _, kind, _ = row
    if kind == "bool" and type(value) is bool:
        return "YES" if value else "NO"
    if kind == "int" and type(value) is int:
        low, high = BOUNDS[key]
        if key != "DisplayWarningLevel":
            low, high = min(low, current), max(high, current)
        if low <= value <= high:
            return str(value)
    if kind == "Color" and isinstance(value, list) and len(value) == 3:
        if all(type(v) is int and 0 <= v <= 255 for v in value):
            return ",".join(map(str, value))
    if kind in config1824.ENUMS and isinstance(value, str) and value in config1824.ENUMS[kind]:
        return value
    if kind == "string" and isinstance(value, str) and len(value) <= 4096:
        if not any(c in value for c in "\0\r\n") and (":" not in value or key == "TextEditor"):
            if key == "TextEditor" and ":" in value and not value.split(":", 1)[1].startswith("\\"):
                raise ProtocolError("invalid_config_value", "Native editor paths use drive:\\path")
            if (value and value == value.strip()) or key == "EditorArgument":
                return value
    raise ProtocolError("invalid_config_value", f"Invalid {kind} value for {key}")


class Settings:
    def __init__(self, vm, *, root=None, encoding=None):
        self.vm = vm
        self.root = vm.root.resolve() if vm is not None else root
        self.encoding = vm.data.encoding if vm is not None else encoding
        self.debug_active = self.debug_values() if vm is not None and vm.program.debug else {}

    def debug_values(self):
        _, text, _, _ = config_file(self.root, "debug/debug.config", self.encoding)
        names = {name: r for r in DEBUG_ITEMS for name in r[:2]}
        values = {}
        for line in text.splitlines():
            key, sep, val = line.partition(":")
            row = names.get(key.strip())
            if row and sep and val.strip():
                try:
                    values[row[0]] = config1824.parsed(row[2], val)
                except ValueError:
                    break
        return values

    def main_values(self):
        return config1824.load(self.root, self.encoding, None, None)

    def fixed_keys(self):
        # Let the runtime parser choose _fixed.config vs fixed.config, parse aliases,
        # and stop at a malformed line exactly as it does on startup.
        values = config1824.load(self.root, self.encoding,
                    lambda p: read_text(p, self.encoding)[0]
                    if p.name.casefold() in {"_fixed.config", "fixed.config"} else "", None)
        return set(values) - {"EditorArgument", MAIN["EditorArgument"][1]}

    def dispatch(self, method, p):
        scope = p.get("scope", "main")
        if self.vm is None and not (method == "config.get" and scope == "main"
                                    and p.get("key") == "AllowMultipleInstances"):
            raise ProtocolError("not_attached", "Attach before using game operations")
        if scope not in ("main", "debug"):
            raise ProtocolError("invalid_scope", "Use main or debug")
        if scope == "debug" and not self.vm.program.debug:
            raise ProtocolError("debug_disabled", "Debug mode required")
        table = MAIN if scope == "main" else DEBUG
        persisted = self.main_values() if scope == "main" else self.debug_values()
        if self.vm is None:
            active = persisted  # Startup snapshot. No program or VM has been created.
        else:
            active = self.vm.data.config if scope == "main" else self.debug_active
        locked = self.fixed_keys() if scope == "main" else set()
        relative = "debug/debug.config"
        if scope == "main":
            relative = next((path.name for path in self.root.iterdir()
                             if path.is_file() and path.name.casefold() == "emuera.config"), "emuera.config")

        def describe(row):
            key, label, kind, default = row
            current = native_value(row, active.get(key, default))
            desc = dict(key=key, label=label, type=kind, default=native_value(row, default),
                        active=current, persisted=native_value(row, persisted.get(key, default)),
                        fixed=key in locked, scope=scope, file=relative,
                        apply="next_config_load" if scope == "debug" else "reboot",
                        inventory_id="config." + key)
            if kind == "int":
                lo, hi = BOUNDS[key]
                desc.update(min=min(lo, current), max=max(hi, current))
                if key == "DisplayWarningLevel":
                    desc.update(min=lo, max=hi)
            if kind in config1824.ENUMS:
                desc["choices"] = list(config1824.ENUMS[kind])
            return desc

        if method == "config.describe" and "key" not in p:
            return {"scope": scope, "items": [describe(row) for row in table.values()]}
        multiple = method == "config.set" and "values" in p
        changes = p["values"] if multiple else {p.get("key"): p.get("value")} if isinstance(p.get("key"), str) else {}
        if not isinstance(changes, dict) or not changes or any(k not in table for k in changes):
            raise ProtocolError("unknown_config_key", "Expected known configuration keys")
        encoded, aliases, items = [], set(), []
        for key, value in changes.items():
            row = table[key]
            desc = describe(row)
            if method in ("config.get", "config.describe"):
                return desc
            if desc["fixed"]:
                raise ProtocolError("config_fixed", key)
            raw = serialization(row, value, desc["active"])
            desc["saved"] = native_value(row, raw)
            items.append(desc)
            encoded.append(row[1] + ":" + raw)
            aliases.update(row[:2])
        if p.get("save_mode", "save") != "save":
            raise ProtocolError("invalid_params", "Unknown save mode")
        path, before, encoding, bom = config_file(self.root, relative, self.encoding)
        lines = [line for line in before.splitlines(keepends=True)
                 if not (":" in line and line.partition(":")[0].strip() in aliases)]
        end = "\r\n" if not before or "\r\n" in before else "\n"
        text = "".join(lines)
        if text and not text.endswith(("\r", "\n")):
            text += end
        text = end.join(encoded) + end + text
        try:
            payload = bom + text.encode(encoding)
        except UnicodeEncodeError as exc:
            raise ProtocolError("config_encoding", "Value cannot be saved in this configuration encoding") from exc
        atomic_write(path, payload)
        on_disk = self.main_values() if scope == "main" else self.debug_values()
        for desc in items:
            row = table[desc["key"]]
            desc["persisted"] = native_value(row, on_disk.get(row[0], row[3]))
        return {"scope": scope, "items": items} if multiple else items[0]



class Controls:
    def __init__(self, session):
        from .v2_debug import Debugger
        self.session = session
        self.settings = Settings(session.vm)
        self.debug = Debugger(session, self.settings.debug_active)
        self.root = self.settings.root
        vm = session.vm
        title_var = vm.data.variables["WINDOW_TITLE"]
        base = vm.data.gamebase
        if "WINDOW_TITLE" not in base and not vm.steps and not title_var.get((0,)):
            game = base.get("TITLE")
            version = int(base.get("VERSION", 0))
            title_var.set((0,), game + " " + version_text(version) if game else "Emuera")
        previous = title_var.write_observer

        def on_title(var, key, old, new):
            if previous:
                previous(var, key, old, new)
            if key == (0,) and old != new:
                session.event("app.state", **self.app_state())

        title_var.write_observer = on_title
        session.event("app.state", **self.app_state())

    def dispatch(self, method, p):
        try:
            if method.startswith("config."):
                save_reboot = (method == "config.set" and p.get("scope", "main") == "main"
                               and p.get("save_mode") in ("save_reboot", "reboot"))
                if save_reboot and not next(a for a in self.actions() if a["action"] == "reboot")["enabled"]:
                    raise ProtocolError("action_unavailable", "Reboot unavailable")
                result = self.settings.dispatch(method, dict(p, save_mode="save") if save_reboot else p)
                if method == "config.set":
                    self.session.event("config.changed", setting=result.copy())
                if save_reboot:
                    result["transition"] = self.invoke({"action": "reboot"})
                return result
            if method.startswith("debug."):
                return self.debug.dispatch(method, p)
            if method == "app.state":
                return self.app_state()
            if method == "app.actions":
                return {"actions": self.actions()}
            if method == "app.invoke":
                return self.invoke(p)
            raise ProtocolError("unknown_method", method)
        except EraError as exc:
            raise ProtocolError(exc.code, exc.message) from exc
        except OSError as exc:
            raise ProtocolError("control_io", str(exc)) from exc

    def app_state(self):
        vm = self.session.vm
        title = vm.data.variables["WINDOW_TITLE"].get((0,))
        return {"title": title, "caption": title + (" (Debug Mode)" if vm.program.debug else ""),
                "engine": "PyEmuera", "version": __version__, "debug": vm.program.debug,
                "menu_visible": config1824.boolean(vm.data.config.get("UseMenu", "YES"))}

    def actions(self):
        s = self.session
        at_wait = s.phase == "input" and s.wait is not None and not getattr(s, "reload_modal", False)
        specs = (
            ("exit", True, [], "app.exit"), ("reboot", True, [], "app.reboot"),
            ("title", at_wait and not s.vm.program.analysis_mode, [], "app.title"),
            ("reload_all", at_wait, [], "app.reload.all"),
            ("reload_files", at_wait, ["paths"], "app.reload.files"),
            ("reload_folder", at_wait, ["directory"], "app.reload.folder"),
            ("output_log", True, ["path"], "app.log"),
            ("system_command", at_wait and getattr(s, "deadline", None) is None
             and "one_" not in s.wait.get("kind", "") and s.wait.get("kind") != "mousekey",
             ["command"], "app.system"),
        )
        return [dict(action=name, enabled=bool(enabled and not s.host_pending and not s.rendering),
                     params=params, inventory_id=ref) for name, enabled, params, ref in specs]

    def invoke(self, p):
        action = p.get("action")
        desc = next((item for item in self.actions() if item["action"] == action), None)
        if desc is None:
            raise ProtocolError("unknown_action", "Unknown app action")
        if "confirmed" in p:
            if type(p["confirmed"]) is not bool:
                raise ProtocolError("invalid_params", "Expected a boolean confirmation")
            if not p["confirmed"]:
                return {"cancelled": True}
        if not desc["enabled"]:
            raise ProtocolError("action_unavailable", f"{action} unavailable in {self.session.phase}")
        paths = ()
        if action == "system_command":
            if "input_id" in p and p["input_id"] != self.session.wait["input_id"]:
                raise ProtocolError("stale_input", "Input wait is no longer current")
            result = self.system_command(p.get("command"))
        elif action == "output_log":
            path = inside(self.root, p.get("path", "emuera.log"))
            if path.suffix.casefold() != ".log":
                raise ProtocolError("invalid_path", "Choose a .log file")
            console = self.session.vm.console
            text = "".join(str(line) + "\r\n" for line in console.log_lines)
            atomic_write(path, codecs.BOM_UTF16_LE + text.encode("utf-16-le", "surrogatepass").decode("utf-16-le", "replace").encode("utf-16-le"))
            result = {"path": path.relative_to(self.root).as_posix(), "lines": len(console.log_lines)}
        else:
            if action == "reload_files":
                names = p.get("paths")
                if not isinstance(names, list) or not 1 <= len(names) <= 256:
                    raise ProtocolError("invalid_params", "Expected 1..256 ERB file paths")
                paths = tuple(inside(self.root, n) for n in names)
                if any(x.suffix.upper() != ".ERB" or not x.is_file() for x in paths):
                    raise ProtocolError("invalid_path", "Expected existing ERB files")
            elif action == "reload_folder":
                folder = inside(self.root, p.get("directory"))
                if not folder.is_dir():
                    raise ProtocolError("invalid_path", "Expected an existing folder")
                paths = (folder,)
            if action in ("reboot", "exit") and self.debug.opened:
                self.debug.close()
            result = self.session.control_transition(action, paths)
        self.session.event("app.result", action=action, result=result)
        return result


    def system_command(self, command):
        """Main-window @ commands retain the current wait unless they change the session."""
        from .v2_debug import checked_text

        checked_text(command)
        if not command.startswith("@") or len(command) == 1:
            raise ProtocolError("invalid_params", "Expected @ followed by a command")
        vm = self.session.vm
        key = command[1:]
        if config1824.boolean(vm.data.config.get("IgnoreCase", "YES")):
            key = key.upper()
        vm.console.write(command, True)
        aliases = {"OUTPUT": "output_log", "OUTPUTLOG": "output_log", "QUIT": "exit",
                   "EXIT": "exit", "REBOOT": "reboot"}
        if key in aliases:
            return self.invoke({"action": aliases[key]})
        if key == "CONFIG":
            return {"open": "config", "scope": "main"}
        if key == "DEBUG":
            return self.debug.dispatch("debug.invoke", {"action": "open"})
        if not config1824.boolean(vm.data.config.get("UseDebugCommand", "NO")):
            raise ProtocolError("debug_command_disabled", "デバッグコマンドを使用できない設定になっています")
        try:
            result = self.debug.main_command(command[1:])
        except RecursionError as exc:
            raise ProtocolError("expression_depth", "Debug expression exceeds the evaluation depth") from exc
        master = vm.get("MASTER")
        if (config1824.boolean(vm.data.config.get("ChangeMasterNameIfDebug", "YES"))
                and 0 <= master < vm.data.character_count):
            for name in ("NAME", "CALLNAME", "NICKNAME"):
                vm.set(f"{name}:{master}", "イカサマ")
        return result
