"""JSON Lines external API for one PyEmuera session.

The protocol reuses the existing CLI loader, Console and VM. It does not
start a second engine, a network server, or a GUI. While this mode owns
stdout, every response is one JSON object followed by a newline. Game text,
prompts and diagnostics stay inside response fields.
"""

from __future__ import annotations

import json
import os
import stat
import sys
import queue
import threading
import uuid
import time

from . import __version__
from .console import Console
from .data import GameData
from .errors import EraError
from .program import Program
from .data import Ref, Variable
from .runtime import VM, _SPECIAL_NAMES

PROTOCOL_VERSION = "pyemuera.jsonl.1"
_INT64_MIN = -9223372036854775808
_INT64_MAX = 9223372036854775807
_RANGE_LIMIT = 100

class ApiStopped(Exception):
    """Control flow for an explicit API session shutdown."""

class ProtocolError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message

class _ApiInput:
    """One input wait. A submitted value belongs only to that wait."""

    def __init__(self, deadline=None):
        self._lock = threading.Lock()
        self._ready = threading.Condition(self._lock)
        self.waiting = False
        self.deadline = deadline
        self.kind = "string"
        self.on_timeout = None
        self._item = None
        self._closed = False
        self._close_reason = None

    def __iter__(self):
        return self

    def __next__(self):
        with self._ready:
            while self._item is None and not self._closed:
                if self.deadline is None:
                    self._ready.wait()
                    continue
                remaining = self.deadline - time.monotonic()
                if remaining <= 0 or not self._ready.wait(remaining):
                    self._item = {"kind": self.kind, "text": "", "timeout": True}
            item = self._item
            self._item = None
            self.waiting = False
            self.deadline = None
        if item is None:
            raise StopIteration
        if item.get("timeout") and self.on_timeout is not None:
            # Runs on the worker thread after _ready was released, so the
            # session may take _state_lock here without inverting against
            # _accept_input (main thread: _state_lock then _ready).
            self.on_timeout()
        return item

    def submit(self, text, kind):
        with self._ready:
            expired = self.deadline is not None and time.monotonic() >= self.deadline
            if not self.waiting or self._item is not None or self._closed or expired:
                raise ProtocolError("not_waiting", "Session is not waiting for input")
            self._item = {"kind": kind, "text": text, "timeout": False}
            self._ready.notify()

    def close(self, reason="eof"):
        with self._ready:
            if not self._closed:
                self._close_reason = reason
            self._item = None
            self._closed = True
            self.waiting = False
            self._ready.notify()

    @property
    def close_reason(self):
        with self._ready:
            return self._close_reason

class _ApiConsole(Console):
    def _wait_without_input(self):
        # Keep the input queue unarmed. Only disconnect or shutdown can wake
        # this wait; ordinary API input must never resume the ERB program.
        next(self.inputs, None)
        raise EraError("Session input closed during TWAIT", code="E_INPUT_EOF")


class _ApiOutput:
    """Keep ERB display text out of the protocol stream."""

    def __init__(self, session):
        self.session = session

    def write(self, data):
        if data:
            self.session.output_chunks.append(data)
        return len(data or "")

    def flush(self):
        return None

    def isatty(self):
        return False
class JsonlSession:
    """One game session driven by request objects."""

    def __init__(self, options, *, stdin, stdout, interrupts=None):
        self.options = options
        self.stdin = stdin
        self.stdout = stdout
        self.interrupts = interrupts
        self.session_id = str(uuid.uuid4())
        self.revision = 0
        self.phase = "starting"
        self.vm = None
        self.error = None
        self.output_chunks = []
        self.inputs = _ApiInput()
        self.worker = None
        self.ready = threading.Event()
        self.input_kind = None
        self.input_default = None
        self.input_accepted = False
        self._state_lock = threading.Lock()
        self._interrupting = False

    def serve(self):
        self._emit(self._hello())
        self._start()
        lines = iter(self.stdin.readline, "")
        if (os.name == "nt" and self.stdin is sys.__stdin__
                and stat.S_ISFIFO(os.fstat(self.stdin.fileno()).st_mode)):
            from .windows_input import pipe_request_lines
            lines = pipe_request_lines(self.stdin)
        while self.phase != "closed":
            self._check_interrupt()
            if self.phase == "error" and self.error and self.error.get("code") == "E_INTERRUPTED":
                break
            try:
                line = next(lines, "")
            except KeyboardInterrupt:
                if not getattr(self.interrupts, "received", None):
                    raise
                self.interrupts.begin_shutdown("jsonl_interrupt")
                self._check_interrupt()
                raise
            if line == "":
                self._finish_eof()
                break
            if not line.strip():
                continue
            self._handle_line(line)

    def _start(self):
        options = self.options
        try:
            from .cli import resolve_game
            root, single = resolve_game(options.game)
            if not any(path.is_dir() and path.name.upper() == "CSV" for path in root.iterdir()):
                raise EraError("csv folder was not found", code="E_NO_CSV")
            console = _ApiConsole(
                self.inputs,
                _ApiOutput(self),
                no_wait=bool(options.no_wait),
                layout=options.layout,
                ambiguous_width=options.ambiguous_width,
            )
            console.columns = options.columns
            console.enable_color("never")
            program = Program(root, options.encoding, options.debug, single)
            program.strict_uncalled_guard = options.entry is None
            data = GameData(root, options.encoding)
            kwargs = {}
            if options.expression_backend is not None:
                kwargs["expression_backend"] = options.expression_backend
            self.vm = VM(
                program,
                data,
                console,
                options.seed,
                options.max_steps,
                options.max_frames,
                **kwargs,
            )
            console.ui = self.vm.ui
            self.vm.saves.format = options.save_format or "json"
            self.vm.saves.native_rng = options.native_rng or "source"
            self.vm.saves.allow_rng_reseed = options.allow_rng_reseed
            console.configure_renderer("stream")
            self.inputs.on_timeout = self._timed_wait_expired
        except Exception as exc:
            with self._state_lock:
                self.phase = "error"
                self.error = _error_body(exc)
                self.revision += 1
                event = self._event_locked("session")
            self._emit(event)
            return
        self.worker = threading.Thread(target=self._run_game, name="pyemuera-jsonl", daemon=True)
        self.worker.start()
    def _wait_for_input(self, kind):
        """Publish the current wait state before the blocking read starts.

        Console.input() calls this with the kind of the wait it is about to
        enter. Record the kind and reset per-wait acceptance here so the
        input_wait event already reports the correct type. Pre-arm the
        input queue so a submission arriving immediately after the event
        is accepted rather than hitting a not_waiting race window.
        """
        # Serialize the wait publication with _accept_input. Without this
        # lock a request carrying the previous revision could slip between
        # the individual field writes below and consume this new wait. The
        # event body is also captured inside the lock: building it after
        # the release could relabel a wait as running when a client that
        # polled get_state had already consumed it.
        with self._state_lock:
            self.input_kind = kind
            self.input_default = getattr(self.vm.console, "_api_input_default", None)
            self.input_accepted = False
            self.phase = "input"
            self.revision += 1
            self.inputs.waiting = True
            self.inputs.kind = kind
            self.inputs.deadline = getattr(self.vm.console, "_api_deadline", None)
            event = self._event_locked("input_wait")
        self.ready.set()
        self._emit(event)

    def _timed_wait_expired(self):
        """Resolve an armed wait that its own deadline consumed.

        The worker calls this when the timed wait expired without a client
        value. The wait is resolved exactly like an accepted input, except
        no submission exists: report execution until the next wait or a
        terminal state instead of leaving the expired wait published.
        """
        with self._state_lock:
            if self.phase == "input":
                self.phase = "running"

    def _run_game(self):
        try:
            self._run_game_body()
        except Exception as exc:
            event = None
            with self._state_lock:
                if self.phase not in {"exited", "error", "closed"}:
                    self.phase = "error"
                    self.error = _error_body(exc)
                    self.revision += 1
                    event = self._event_locked("session")
            self.ready.set()
            if event is not None:
                self._emit(event)

    def _run_game_body(self):
        console = self.vm.console
        # No _read_input_entry wrapper: Console.input() calls _api_wait(kind)
        # before the blocking read, so _wait_for_input records the correct
        # kind and acceptance state. The old three-argument Host contract
        # stays intact for embedders that override _read_input_entry.
        console._api_wait = self._wait_for_input
        self._install_timeout_deadline(console)
        while True:
            try:
                self.vm.run(self.options.entry)
                terminal_phase = "exited"
                terminal_error = None
                break
            except Exception as exc:
                if self._interrupting:
                    return
                if (getattr(exc, "code", None) == "E_INPUT_EOF"
                        and self.inputs.close_reason == "shutdown"):
                    self.ready.set()
                    return
                terminal_phase = (
                    "exited" if getattr(exc, "code", None) == "E_INPUT_EOF" else "error"
                )
                terminal_error = _error_body(exc)
                break
        # One lock acquisition owns the terminal phase, the error, the
        # revision increment and the event body. Split acquisitions could
        # publish the terminal phase while the revision still pointed at
        # the last wait.
        with self._state_lock:
            # A shutdown or EOF acknowledgement already closed this session
            # while the worker was still executing (its join timed out).
            # The abandoned game tail must not reopen the wire: no phase
            # overwrite, no second revision bump, no late session event.
            if self.phase == "closed":
                self.ready.set()
                return
            self.phase = terminal_phase
            self.error = terminal_error
            self.revision += 1
            event = self._event_locked("session")
        self.ready.set()
        self._emit(event)

    def _install_timeout_deadline(self, console):
        original = console.input

        def input_with_deadline(*args, **kwargs):
            timeout_ms = kwargs.get("timeout_ms")
            default = kwargs.get("default")
            if default is None and len(args) > 1:
                default = args[1]
            previous_default = getattr(console, "_api_input_default", None)
            console._api_deadline = (
                None if timeout_ms is None else time.monotonic() + timeout_ms / 1000
            )
            console._api_input_default = default
            try:
                return original(*args, **kwargs)
            finally:
                console._api_deadline = None
                console._api_input_default = previous_default

        console.input = input_with_deadline

    def _check_interrupt(self):
        received = getattr(self.interrupts, "received", None)
        if not received or self.phase in {"exited", "error", "closed"}:
            return
        self._interrupting = True
        self.inputs.close(reason="interrupt")
        if self.worker is not None and threading.current_thread() is not self.worker:
            self.worker.join(timeout=2)
        event = None
        with self._state_lock:
            # The worker may have reached a terminal state while the main
            # thread was joining it; never overwrite the game's own result.
            if self.phase not in {"exited", "error", "closed"}:
                self.phase = "error"
                self.error = {
                    "code": "E_INTERRUPTED",
                    "message": "Host interruption",
                    "signal": received.get("signal") if isinstance(received, dict) else None,
                }
                self.revision += 1
                event = self._event_locked("interrupt")
        if event is not None:
            self._emit(event)

    def _handle_line(self, line):
        self._check_interrupt()
        if self.phase == "error" and self.error and self.error.get("code") == "E_INTERRUPTED":
            request_id = None
            try:
                parsed = json.loads(line)
                if isinstance(parsed, dict) and isinstance(parsed.get("id"), str):
                    request_id = parsed["id"]
            except json.JSONDecodeError:
                request_id = None
            self._fail(request_id, "interrupted", "Host interruption")
            return
        try:
            request = json.loads(line)
        except json.JSONDecodeError as exc:
            self._fail(None, "invalid_json", "Request is not one JSON object: " + exc.msg)
            return
        if not isinstance(request, dict):
            self._fail(None, "invalid_request", "Request must be a JSON object")
            return
        request_id = request.get("id")
        if not isinstance(request_id, str) or not request_id:
            shown = request_id if isinstance(request_id, str) else None
            self._fail(shown, "invalid_request", "Request id must be a non-empty string")
            return
        if request.get("protocol") != PROTOCOL_VERSION:
            self._fail(request_id, "protocol_mismatch", "protocol must be " + PROTOCOL_VERSION)
            return
        if request.get("session") != self.session_id:
            self._fail(request_id, "unknown_session", "session does not match this process")
            return
        method = request.get("method")
        params = request.get("params", {})
        if params is None:
            params = {}
        if not isinstance(params, dict):
            self._fail(request_id, "invalid_request", "params must be an object")
            return
        revision = None
        try:
            if method == "get_choices":
                with self._state_lock:
                    result = {"choices": self._choices()}
                    revision = self.revision
            else:
                result = self._dispatch(method, params)
        except ApiStopped:
            with self._state_lock:
                interrupted = (
                    self.phase == "error"
                    and self.error is not None
                    and self.error.get("code") == "E_INTERRUPTED"
                )
                body = None
                if not interrupted:
                    self.phase = "closed"
                    body = self._snapshot_locked()
            if interrupted:
                self._fail(request_id, "interrupted", "Host interruption")
                return
            self._succeed(request_id, body)
            return
        except ProtocolError as exc:
            self._fail(request_id, exc.code, exc.message)
            return
        except Exception as exc:
            self._fail(request_id, "internal_error", type(exc).__name__ + ": " + str(exc))
            return
        self._succeed(request_id, result, revision=revision)
    def _dispatch(self, method, params):
        if method == "get_state":
            return self._snapshot()
        if method == "get_variable":
            return {"variable": self._variable(params)}
        if method == "get_range":
            return {"range": self._range(params)}
        if method == "input":
            return self._submit_input(params)
        if method == "resume":
            return self._snapshot()
        if method == "shutdown":
            self._shutdown()
            raise ApiStopped
        raise ProtocolError("unknown_method", "Unknown method")

    def _submit_input(self, params):
        with self._state_lock:
            self._accept_input(params)
            # Built inside the same lock as the acceptance, so the response
            # deterministically reports the accepted wait as running.
            return self._snapshot_locked()

    def _accept_input(self, params):
        if self.phase in {"exited", "error", "closed"}:
            raise ProtocolError("session_closed", "Session is no longer accepting input")
        if self.phase != "input" or not self.inputs.waiting:
            raise ProtocolError("not_waiting", "Session is not waiting for input")
        revision = params.get("revision")
        if type(revision) is not int or isinstance(revision, bool):
            raise ProtocolError("invalid_input", "revision must be an integer")
        if revision != self.revision:
            raise ProtocolError("stale_revision", "revision does not match the current state")
        if self.input_accepted:
            raise ProtocolError(
                "not_waiting", "Input already accepted for this wait"
            )
        choice_id = params.get("choice")
        kind = self.input_kind or "string"
        default = self.input_default
        if choice_id is not None:
            submitted = self._choice_text(choice_id, kind, default)
        else:
            submitted = _input_text(params.get("value"), kind, default)
        self.input_accepted = True
        self.inputs.submit(submitted, kind)
        # The wait is consumed. Report execution until the next wait or a
        # terminal state instead of leaving the previous wait published.
        self.phase = "running"

    def _choice_text(self, choice_id, kind, default=None):
        if not isinstance(choice_id, str) or not choice_id:
            raise ProtocolError("invalid_input", "choice must be a choice id")
        selected = next((item for item in self._choices() if item["id"] == choice_id), None)
        if selected is None:
            raise ProtocolError("invalid_input", "choice is not in the current revision")
        return _input_text(selected["value"], kind, default)

    def _shutdown(self):
        self.inputs.close(reason="shutdown")
        if self.worker is not None:
            self.worker.join(timeout=2)
        if getattr(self.interrupts, "received", None) and self.phase not in {"exited", "error", "closed"}:
            self._check_interrupt()
        with self._state_lock:
            if self.phase not in {"exited", "error", "closed"}:
                self.phase = "closed"
                self.revision += 1

    def _finish_eof(self):
        """Close the session on stdin EOF instead of leaving a phantom wait.

        The worker may be blocked inside _ApiInput.__next__. Closing the
        queue wakes it with StopIteration, Console converts that to
        E_INPUT_EOF, and _run_game_body records the exit. After the worker
        finishes, the final eof event reports the actual terminal phase.
        """
        self.inputs.close(reason="eof")
        if self.worker is not None:
            self.worker.join(timeout=2)
        with self._state_lock:
            if self.phase not in {"exited", "error", "closed"}:
                self.phase = "closed"
                self.revision += 1
            event = self._event_locked("eof")
        self._emit(event)

    def _variable(self, params):
        if self.vm is None:
            raise ProtocolError("not_ready", "Game state is not available")
        name = params.get("name")
        if not isinstance(name, str) or not name.strip():
            raise ProtocolError("invalid_variable", "name must be a variable expression")
        try:
            ref = self._pure_ref(name)
        except EraError as exc:
            raise ProtocolError("invalid_variable", exc.message) from exc
        value = ref.get()
        return _typed_value(name, ref.variable.string, value)

    def _pure_ref(self, name):
        node = self.vm.expression_node(name)
        if node[0] != "var" or not _literal_indices(node[2]):
            raise ProtocolError(
                "invalid_variable", "name must use only literal indices"
            )
        return self.vm.ref_node(node)

    def _range(self, params):
        if self.vm is None:
            raise ProtocolError("not_ready", "Game state is not available")
        name = params.get("name")
        if not isinstance(name, str) or not name.strip():
            raise ProtocolError("invalid_variable", "name must be an array variable")
        key_name = name.upper()
        if self.vm.frames and isinstance(self.vm.frames[-1].scope.get(key_name), Ref):
            raise ProtocolError("invalid_variable", name + " is a REF alias")
        try:
            variable = self.vm.lookup(name)
        except EraError as exc:
            raise ProtocolError("invalid_variable", exc.message) from exc
        if (
            not isinstance(variable, Variable)
            or isinstance(variable, Ref)
            or variable.character
            or len(variable.dims) != 1
            or key_name in _SPECIAL_NAMES
            or key_name in {"TARGET", "ASSI", "RAND"}
        ):
            raise ProtocolError(
                "invalid_variable",
                name + " cannot be read as a one-dimensional array range",
            )
        if params.get("offset") is None:
            raise ProtocolError("invalid_variable", "offset must be a non-negative integer")
        offset = _bounded_count(params["offset"], "offset")
        count = _bounded_count(params.get("count"), "count")
        if count is None:
            raise ProtocolError("invalid_variable", "count is required")
        if count > _RANGE_LIMIT or offset > variable.dims[0]:
            raise ProtocolError("invalid_variable", "range exceeds the array window")
        end = min(offset + count, variable.dims[0])
        values = []
        for index in range(offset, end):
            key = (index,)
            variable.validate(key)
            values.append(_typed_value(name, variable.string, variable.values.get(key, variable.default))["value"])
        return {
            "name": name,
            "type": "string" if variable.string else "integer",
            "dimensions": list(variable.dims),
            "offset": offset,
            "count": end - offset,
            "values": values,
        }

    def _choices(self):
        if self.vm is None or self.phase != "input":
            return []
        kind = self.input_kind or "string"
        default = self.input_default
        console = self.vm.console
        rows = []
        # The game can render while an API client reads the running state.
        # Copy the deque before iteration. Flushed rows are immutable tuples.
        current = console.markup_current.copy()
        if current:
            rows.append(current)
        rows.extend(row for row, _alignment in console.markup_lines.copy())
        choices = []
        seen = set()
        for row in rows:
            for label, style in row:
                button = getattr(style, "button", None)
                if not button or button[0] is None:
                    continue
                value = button[0]
                key = (type(value).__name__, value, label)
                if key in seen:
                    continue
                seen.add(key)
                typed = _typed_value("choice", isinstance(value, str), value)
                try:
                    _input_text(typed, kind, default)
                except ProtocolError as error:
                    if error.code != "invalid_input":
                        raise
                    continue
                choices.append({
                    "id": "choice-" + str(len(seen)),
                    "revision": self.revision,
                    "label": label,
                    "value": typed,
                })
        return choices

    def _snapshot(self):
        with self._state_lock:
            return self._snapshot_locked()

    def _snapshot_locked(self):
        """Build one consistent state view. The caller must hold
        _state_lock. Each field is read exactly once, so the body can
        never mix two states of a concurrent transition."""
        phase = self.phase
        revision = self.revision
        body = {
            "protocol": PROTOCOL_VERSION,
            "session": self.session_id,
            "revision": revision,
            "phase": phase,
            "engine_version": __version__,
            "exit_reason": None if self.vm is None else self.vm.exit_reason,
            "output": "".join(self.output_chunks),
            "choices": self._choices(),
            "error": self.error,
        }
        if phase == "input":
            body["input"] = {"kind": self.input_kind or "string", "revision": revision}
        return body

    def _hello(self):
        return {
            "protocol": PROTOCOL_VERSION,
            "type": "hello",
            "session": self.session_id,
            "revision": self.revision,
            "engine_version": __version__,
        }

    def _event_locked(self, name):
        """Build an event body from the locked-in state. The caller must
        hold _state_lock; the returned body is safe to emit after release."""
        body = self._snapshot_locked()
        body["type"] = "event"
        body["event"] = name
        return body

    def _succeed(self, request_id, result, *, revision=None):
        # A state-bearing result was captured under _state_lock. Read the
        # envelope revision from that snapshot so the outer level can never
        # disagree with the result body when a transition lands between the
        # snapshot and the emit. Non-state results keep the live revision.
        if revision is None:
            revision = self.revision
            if isinstance(result, dict) and type(result.get("revision")) is int:
                revision = result["revision"]
        self._emit({
            "protocol": PROTOCOL_VERSION,
            "type": "result",
            "id": request_id,
            "session": self.session_id,
            "revision": revision,
            "ok": True,
            "result": result,
        })

    def _fail(self, request_id, code, message):
        body = {
            "protocol": PROTOCOL_VERSION,
            "type": "error",
            "session": self.session_id,
            "revision": self.revision,
            "ok": False,
            "error": {"code": code, "message": message},
        }
        if request_id is not None:
            body["id"] = request_id
        self._emit(body)

    def _emit(self, body):
        self.stdout.write(json.dumps(body, ensure_ascii=False, separators=(chr(44), chr(58))) + chr(10))
        self.stdout.flush()
def _input_text(value, kind, default=None):
    if not isinstance(value, dict) or value.get("type") not in {"integer", "string"}:
        raise ProtocolError("invalid_input", "value must be a typed integer or string object")
    expects_integer = "integer" in kind and "string" not in kind
    if expects_integer and value["type"] != "integer":
        raise ProtocolError("invalid_input", "This input expects an integer value")
    if not expects_integer and value["type"] != "string":
        raise ProtocolError("invalid_input", "This input expects a string value")
    raw = value.get("value")
    if value["type"] == "integer":
        # Accept both a JSON number and a decimal string. JavaScript clients
        # must send strings for values outside Number.MAX_SAFE_INTEGER;
        # Python clients may send either form interchangeably.
        if isinstance(raw, str):
            if raw == "":
                # Empty Enter, expressed with the wait's own value type.
                # Console.input applies the command default and keeps a
                # timed deadline running, so the client never has to guess
                # the default. A defaultless integer wait rejects it: the
                # CLI host would re-prompt, which is a host-side read loop
                # rather than a game state change, so the API refuses the
                # value without consuming the wait instead.
                if default is None:
                    raise ProtocolError(
                        "invalid_input",
                        "This integer input has no default; submit an integer value",
                    )
                return ""
            candidate = raw.strip()
            try:
                parsed = int(candidate, 10)
            except ValueError:
                raise ProtocolError(
                    "invalid_input", "integer value must be an Int64 decimal string"
                )
        elif type(raw) is int and not isinstance(raw, bool):
            parsed = raw
        else:
            raise ProtocolError(
                "invalid_input", "integer value must be an Int64 or decimal string"
            )
        if not _INT64_MIN <= parsed <= _INT64_MAX:
            raise ProtocolError("invalid_input", "integer value must be an Int64")
        return str(parsed)
    if not isinstance(raw, str):
        raise ProtocolError("invalid_input", "string value must be a JSON string")
    return raw


def _literal_indices(indices):
    return all(item[0] == "lit" and isinstance(item[1], int) for item in indices)


def _bounded_count(value, label):
    if value is None:
        return None
    if type(value) is not int or isinstance(value, bool) or value < 0:
        raise ProtocolError("invalid_variable", label + " must be a non-negative integer")
    return value


def _typed_value(name, string, value):
    if string:
        if not isinstance(value, str):
            raise ProtocolError("invalid_variable", name + " is not a string")
        return {"name": name, "type": "string", "value": value}
    if type(value) is not int or isinstance(value, bool):
        raise ProtocolError("invalid_variable", name + " is not an Int64")
    # Return int64 as a decimal string so JavaScript JSON.parse preserves
    # the exact value for the full Int64 range. Python clients convert with
    # int(result["value"]).
    return {"name": name, "type": "integer", "value": str(value)}

def _error_body(exc):
    if isinstance(exc, EraError):
        return {"code": exc.code, "message": exc.message + " | " + repr(exc.__cause__)}
    return {"code": "E_INTERNAL", "message": type(exc).__name__ + ": " + str(exc)}

def serve(options, *, stdin=None, stdout=None, interrupts=None):
    import sys
    session = JsonlSession(
        options,
        stdin=sys.stdin if stdin is None else stdin,
        stdout=sys.stdout if stdout is None else stdout,
        interrupts=interrupts,
    )
    session.serve()
    if session.error is not None:
        return 1
    return 0
