"""Bounded UTF-8 records. One daemon owns the output fd, including partial writes."""
from collections import deque
import io
import json
import os
import queue
import threading

from .jsonl_api import ProtocolError

LINE = 1024 * 1024
PENDING = 8 * LINE
RESERVE = 64 * 1024
SHUTDOWN_SECONDS = 1.0


def encode(message):
    return (json.dumps(message, ensure_ascii=False, allow_nan=False, separators=(",", ":")) + "\n").encode("utf-8")


class Stopped(BaseException):
    """Unwind VM/host waits without turning intentional shutdown into an ERB error."""


class Writer:
    def __init__(self, fd):
        self.fd = fd
        self.queue = deque()
        self.pending = 0
        self.condition = threading.Condition()
        self.closed = False
        self.failed = threading.Event()
        self.thread = threading.Thread(target=self.run, name="jsonl-v2-writer", daemon=True)
        self.thread.start()

    def send(self, message, *, priority=False):
        self.send_encoded(encode(message), priority=priority)

    def send_encoded(self, data, *, priority=False):
        if len(data) > LINE:
            raise ProtocolError("line_too_large", "Response exceeds the negotiated line limit")
        with self.condition:
            limit = PENDING if priority else PENDING - RESERVE
            while not self.closed and self.pending + len(data) > limit:
                self.condition.wait()
            if self.closed:
                raise Stopped()
            self.pending += len(data)
            self.queue.append(data)
            self.condition.notify_all()

    def finish(self, final=()):
        with self.condition:
            if self.closed:
                return
            # A shutdown may discard undelivered frames. Retain small normal
            # tails when there is room, so terminal results keep their order.
            tail = [encode(item) for item in final]
            if self.pending + sum(map(len, tail)) > PENDING:
                self.queue.clear()
            self.queue.extend(tail)
            self.closed = True
            self.condition.notify_all()

    def run(self):
        try:
            while True:
                with self.condition:
                    while not self.queue and not self.closed:
                        self.condition.wait()
                    if not self.queue:
                        return
                    data = self.queue.popleft()
                remaining = memoryview(data)
                while remaining:
                    consumed = os.write(self.fd, remaining)
                    if consumed <= 0:
                        raise BrokenPipeError()
                    remaining = remaining[consumed:]
                with self.condition:
                    self.pending -= len(data)
                    self.condition.notify_all()
        except OSError:
            self.failed.set()
            self.finish()


def _not_finite(value):
    raise ValueError("Non-finite JSON number")


def read_requests(fd, inbox, closing):
    # Private buffer so shutdown cannot wait on a daemon holding sys.stdin's lock.
    with io.BufferedReader(io.FileIO(fd, "rb", closefd=False)) as stream:
        try:
            while not closing.is_set():
                raw = stream.readline(LINE + 1)
                if not raw:
                    break
                if len(raw) > LINE:
                    while raw and not raw.endswith(b"\n"):
                        raw = stream.readline(LINE + 1)
                    value = ProtocolError("line_too_large", "Request exceeds the negotiated line limit")
                else:
                    try:
                        value = json.loads(raw.decode("utf-8"), parse_constant=_not_finite)
                        # Reject unpaired surrogate escapes before UTF-8 serialization.
                        if b"\\u" in raw:
                            encode(value)
                    except (ValueError, RecursionError) as exc:
                        value = ProtocolError("invalid_json", str(exc))
                inbox.put(value)
        except OSError:
            pass
        finally:
            inbox.put(EOFError())

