"""Debug dialog operations for a JSONL session. All VM access is owner-thread only."""
from __future__ import annotations

from collections import deque
from contextlib import contextmanager

from .errors import EraError, InternalError, Location
from .jsonl_api import ProtocolError
from .printing import forms_input
from .program import Function, Instruction, command
from .registry import COMMAND_SPECS, SYNTAX_SPECS
from .runtime import Frame
from .text import find_assignment, read_text, strip_comment
from .v2_controls import atomic_write, inside

WATCH_PATH = "debug/watchlist.csv"
CONSOLE_PATH = "debug/console.log"
# EmueraConsole.DebugCommand checks FLOW_CONTROL before WAIT_INPUT, METHOD_SAFE,
# IS_PARTIAL and the four explicit exclusions. FLOW_CONTROL includes markers.
FLOW_CONTROL = frozenset("""
    BEGIN SAVEGAME LOADGAME LOADDATA SIF IF ELSE ELSEIF ENDIF SELECTCASE CASE
    CASEELSE ENDSELECT REPEAT REND FOR NEXT WHILE WEND DO LOOP CONTINUE BREAK
    RETURN RETURNFORM RETURNF CALLTRAIN STOPCALLTRAIN DOTRAIN JUMP CALL TRYJUMP
    TRYCALL JUMPFORM CALLFORM TRYJUMPFORM TRYCALLFORM TRYCJUMP TRYCCALL
    TRYCJUMPFORM TRYCCALLFORM CALLEVENT RESTART GOTO TRYGOTO GOTOFORM TRYGOTOFORM
    TRYCGOTO TRYCGOTOFORM CATCH ENDCATCH TRYCALLLIST TRYJUMPLIST TRYGOTOLIST
    FUNC ENDFUNC
""".split())
EXCLUDED = {"PUTFORM", "UPCHECK", "CUPCHECK", "SAVEDATA"}
OPERATIONS = {
    "open": "debug.open", "close": "debug.local", "topmost": "debug.local",
    "watch_set": "debug.watch", "watch_load": "debug.watch", "watch_save": "debug.watch",
    "command": "debug.command", "clear": "debug.inspect",
}


def checked_text(text):
    if not isinstance(text, str) or not text.strip() or len(text) > 1024 or any(c in text for c in "\r\n\0"):
        raise ProtocolError("invalid_debug_expression", "Expected a single ERB expression of 1..1024 characters")
    return text


def watch_list(values):
    if not isinstance(values, list) or len(values) > 64:
        raise ProtocolError("invalid_watch_list", "Expected up to 64 watch expressions")
    return [checked_text(item) for item in values if item != ""]


def check_instruction(op, spec):
    if op in FLOW_CONTROL:
        raise ProtocolError("debug_command_forbidden", "フロー制御命令は使用できません")
    # FunctionIdentifier registers built-in expression methods as METHOD_SAFE
    # statements as well. Explicit command registrations take precedence.
    safe = spec.get("method_safe", spec.get("family") == "expression")
    if not safe or spec.get("wait") or op in SYNTAX_SPECS or op in EXCLUDED:
        raise ProtocolError("debug_command_forbidden", op + "命令は使用できません")


def typed(value):
    if isinstance(value, str) and len(value) > 2048:
        raise ProtocolError("debug_value_limit", "Debug value exceeds 2048 characters")
    return {"type": "string" if isinstance(value, str) else "integer", "value": str(value)}


class DebugVMMixin:
    """GuiVM's optional diagnostic output sink; CLI retains its stderr projection."""

    def execute(self, frame, ins, pc):
        if self.program.debug and ins.op.startswith("DEBUG"):
            debug = self.gui_session.controls.debug
            if ins.op == "DEBUGCLEAR":
                debug.clear()
                return
            spec = COMMAND_SPECS.get(ins.op)
            if spec and spec.get("debug"):
                text = self.format(ins.arg) if spec["argument_mode"] == "form" else ins.arg
                debug.write(text, spec["newline"])
                return
        return super().execute(frame, ins, pc)


class Debugger:
    def __init__(self, session, defaults):
        self.session = session
        self.vm = session.vm
        self.root = self.vm.root.resolve()
        self.enabled = self.vm.program.debug
        self.topmost = defaults.get("DebugWindowTopMost", "YES") == "YES"
        self.start_topmost = self.topmost
        self.opened = False
        self.script_depth = None
        self.watch = []
        self.watch_error = None
        self.log = deque(maxlen=256)
        self.current = ""
        if self.enabled and defaults.get("DebugShowWindow", "YES") == "YES":
            self.open()

    def write(self, text, newline=True):
        parts = (self.current + text).replace("\r\n", "\n").split("\n")
        self.log.extend(part[-2048:] for part in parts[:-1])
        self.current = parts[-1][-2048:]
        if newline:
            self.log.append(self.current)
            self.current = ""

    def clear(self):
        self.log.clear()
        self.current = ""

    def load_watch(self):
        path = inside(self.root, WATCH_PATH)
        if path.is_file():
            if path.stat().st_size > 262144:
                raise ProtocolError("invalid_watch_list", "Watch file exceeds 256 KiB")
            text, _ = read_text(path, self.vm.data.encoding)
            self.watch = watch_list(text.splitlines())
        self.watch_error = None

    def save(self, relative, text):
        codec = self.vm.data.encoding
        payload = text.encode("cp932" if codec == "auto" else codec, errors="replace")
        atomic_write(inside(self.root, relative), payload)

    def open(self):
        if not self.opened:
            self.watch = []
            try:
                self.load_watch()
            except (ProtocolError, EraError, OSError) as exc:
                self.watch_error = {"code": getattr(exc, "code", "control_io"), "message": str(exc)}
            self.topmost = self.start_topmost
            self.opened = True

    def close(self):
        if self.watch_error is None:
            self.save_watch()
        self.save(CONSOLE_PATH, "".join(line + "\r\n" for line in self.log) + self.current)
        self.opened = False

    def save_watch(self):
        if self.watch_error is not None:
            raise ProtocolError("invalid_watch_list", "Replace or reload the watch list before saving")
        self.save(WATCH_PATH, "".join(item + "\r\n" for item in self.watch))

    def state(self):
        return {"debug": self.enabled, "open": self.opened, "topmost": self.topmost,
                "phase": self.session.phase, "watch_count": len(self.watch), "watch_error": self.watch_error}

    def available(self, action):
        if not self.enabled or self.script_depth is not None or self.session.host_pending or self.session.rendering:
            return False
        if action == "command":
            return self.opened and self.session.phase == "input" and self.session.wait is not None
        return self.opened or action == "open"

    def dispatch(self, method, p):
        if method == "debug.describe":
            operations = [{"action": a, "enabled": self.available(a), "inventory_id": ref,
                           "params": {"command": ["erb_text"], "topmost": ["value"],
                                      "watch_set": ["expressions"]}.get(a, [])}
                          for a, ref in OPERATIONS.items()]
            return {**self.state(), "operations": operations}
        if not self.enabled:
            raise ProtocolError("debug_disabled", "Start with --debug")
        if method == "debug.inspect":
            return self.inspect(p)
        action = p.get("action")
        if not isinstance(action, str) or action not in OPERATIONS:
            raise ProtocolError("unknown_action", "Unknown debug action")
        if not self.available(action):
            raise ProtocolError("action_unavailable", f"Debug {action} unavailable in current state")
        if action == "command":
            return self.command(checked_text(p.get("erb_text")))
        if action == "open":
            self.open()
        elif action == "close":
            self.close()
        elif action == "watch_load":
            self.load_watch()
        elif action == "watch_set":
            self.watch = watch_list(p.get("expressions"))
            self.watch_error = None
        elif action == "watch_save":
            self.save_watch()
        elif action == "clear":
            self.clear()
        elif action == "topmost":
            if type(p.get("value")) is not bool:
                raise ProtocolError("invalid_params", "topmost requires a boolean")
            self.topmost = p["value"]
        state = self.state()
        self.session.event("debug.state", action=action, **state)
        return state

    def inspect(self, p):
        kind = p.get("kind", "state")
        if kind == "state":
            return self.state()
        if kind == "trace":
            frames = []
            for frame in self.vm.frames[:self.script_depth]:
                loc = frame.instruction_location or frame.function.location
                frames.append({"function": frame.function.name, "file": loc.path, "line": loc.line})
            return {"frames": frames, "phase": self.session.phase}
        if kind == "console":
            return {"lines": list(self.log), "current": self.current}
        if kind != "watch":
            raise ProtocolError("invalid_params", "Unknown debug view")
        exprs = watch_list(p["expressions"]) if "expressions" in p else self.watch
        if not self.available("command"):
            raise ProtocolError("action_unavailable", "Watch evaluation requires an open debugger at input")
        rows = []
        with self.execution():
            for text in exprs:
                try:
                    value = typed(self.vm.eval_get_value(strip_comment(text)))
                    rows.append({"expression": text, **value})
                except Exception as exc:
                    rows.append({"expression": text, "error": self.error(exc)})
        return {"rows": rows}

    @staticmethod
    def error(exc):
        if not isinstance(exc, (ProtocolError, EraError, RecursionError)):
            exc = InternalError(exc)
        return {"code": getattr(exc, "code", "expression_depth"),
                "message": (getattr(exc, "diagnostic_message", None)
                            or getattr(exc, "message", None) or str(exc))[:2048]}

    @contextmanager
    def execution(self, *, main=False):
        # A method may pump host replies and the incoming request queue. Never
        # start another debugger evaluation on a transient method frame.
        session = self.session
        if (self.script_depth is not None or session.phase != "input" or session.wait is None
                or session.host_pending or session.rendering):
            raise ProtocolError("action_unavailable", "Debug execution requires an input wait")
        self.script_depth = len(self.vm.frames)
        location = self.vm.location
        try:
            yield
        finally:
            # call_expr unwinds its method frames even on THROW. Restore the
            # caller's diagnostic location while keeping real ERB side effects.
            self.vm.location = location
            try:
                if getattr(session, "frames", None) and (main or (
                        session.auto_redraw() and session.last_line != self.vm.console.log_lines.generation)):
                    session.present()
            finally:
                self.script_depth = None

    def assignment(self, arg):
        found = find_assignment(arg, legacy=True, preserve_rhs=True)
        if found:
            lhs, op, rhs = found
            if op == "==":
                arg = lhs + "=" + rhs
        else:
            lhs = arg[2:] if arg.startswith(("++", "--")) else arg.rstrip()[:-2]
        node = self.vm.expression_node(lhs)
        if node[0] != "var":
            raise ProtocolError("invalid_debug_target", "Assignment requires an ERB variable")
        variable = self.vm.lookup(node[1])
        # Observe the write so returning its value never evaluates an index twice.
        previous = variable.write_observer
        value = None
        def record(var, key, old, new):
            nonlocal value
            value = new
            if previous is not None:
                previous(var, key, old, new)
        variable.write_observer = record
        try:
            self.vm._assignment(arg)
        finally:
            variable.write_observer = previous
        return typed(value) if value is not None else {"executed": "SET"}

    def evaluate_command(self, text):
        vm = self.vm
        source = text.lstrip()
        op, arg = command(source)
        if not COMMAND_SPECS.get(op, {}).get("preserve_raw_semicolons"):
            source = strip_comment(source).lstrip()
            op, arg = command(source)
        if op == "_ASSIGN" and source.split(None, 1)[0].upper() != "_ASSIGN":
            return "assignment", self.assignment(arg)
        if op not in COMMAND_SPECS and op not in SYNTAX_SPECS:
            return "expression", typed(vm.eval(source))

        spec = COMMAND_SPECS.get(op, {})
        check_instruction(op, spec)
        loc = Location("<debug>", 1)
        frame = vm.frames[-1] if vm.frames else Frame(Function("<debug>", [], loc), {})
        from .command_arguments import check
        from .load_arguments import StaticContext
        from .load_builders import dispatch

        context = StaticContext(vm, frame.function)
        context.runtime = True
        if not check(context, op, arg, spec):
            if spec.get("load_argument_contract"):
                dispatch(context, op, arg, spec)
            else:
                context.statement(op, arg)
        vm.execute(frame, Instruction(op, arg, loc), frame.pc)
        return "instruction", {"executed": op}

    def command(self, text):
        return self.run_command(text, main=False)

    def main_command(self, text):
        """Controls.system_command already echoed the leading @ and checked the config."""
        return self.run_command(text, main=True)

    def run_command(self, text, *, main):
        session = self.session
        console = self.vm.console
        with self.execution(main=main):
            if not main:
                self.write(text)
            try:
                kind, result = self.evaluate_command(text)
                if kind == "expression":
                    if main:
                        value = result["value"]
                        if result["type"] == "string":
                            # Native string expressions at the main prompt use PRINTFORMSL.
                            value = self.vm.format(forms_input(value))
                        console.write(value, True)
                    else:
                        self.write(result["value"])
                elif main and kind == "assignment":
                    console.write(text, True)
            except Exception as exc:
                error = self.error(exc)
                if main:
                    if console.current or console.log_current:
                        console.write("", True)
                    console.write(error["message"], True)
                if not main or self.enabled:
                    self.write(error["message"])
                    session.event("debug.output", error=error)
                raise ProtocolError(error["code"], error["message"]) from exc
            finally:
                if main and (console.current or console.log_current):
                    console.write("", True)
            if not main:
                payload = ({"value_type": result["type"], "value": result["value"]}
                           if "value" in result else result)
                session.event("debug.output", **payload)
            return result
