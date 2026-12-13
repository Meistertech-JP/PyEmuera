"""Interruptible Windows *cooked* line input, separate from game semantics.

ReadConsoleW remains responsible for editing, Unicode and IME composition. A
dedicated native reader avoids the Python stdin buffer lock. The main thread
blocks on a completion signal for at most 50 ms before returning to Python signal checks.
CancelSynchronousIo targets only that reader, never a VM or a pooled thread.
"""

import ctypes
import threading
import time
from ctypes import wintypes

from .errors import EraError


CHECKPOINT_SECONDS = 0.05
CANCEL_SECONDS = 2.0
EOF_CHECKPOINT_SECONDS = CHECKPOINT_SECONDS
_unfinished = {}  # A failed host cancellation must not acquire stdin twice.


def pipe_request_lines(stream):
    """Read UTF-8 JSONL from a Windows pipe, checking signals even mid-frame."""
    import msvcrt
    import os

    fd = stream.fileno()
    handle = wintypes.HANDLE(msvcrt.get_osfhandle(fd))
    peek = ctypes.WinDLL("kernel32", use_last_error=True).PeekNamedPipe
    available = wintypes.DWORD()
    pending = bytearray()
    while True:
        if not peek(handle, None, 0, None, ctypes.byref(available), None):
            error = ctypes.get_last_error()
            if error not in (109, 232):  # ERROR_BROKEN_PIPE, ERROR_NO_DATA
                raise ctypes.WinError(error)
            break
        if not available.value:
            time.sleep(CHECKPOINT_SECONDS)
            continue
        block = os.read(fd, min(65536, available.value))
        if not block:
            break
        chunks = block.split(b"\n")
        pending.extend(chunks[0])
        for chunk in chunks[1:]:
            yield pending.decode("utf-8") + "\n"
            pending = bytearray(chunk)
    if pending:
        yield pending.decode("utf-8")


def _empty_read_checkpoint(status):
    """Give Python one bounded delivery window; never invent a signal receipt."""
    status['empty_read_signal_checkpoint_seconds'] = EOF_CHECKPOINT_SECONDS
    threading.Event().wait(EOF_CHECKPOINT_SECONDS)


class Win32ConsoleLine:
    def __init__(self, api, handle, mode):
        self.api, self.handle, self.mode = api, handle, mode
        self.read_observation = None
        self.cancel_observation = None

    @classmethod
    def from_stream(cls, stream, status):
        """Select actual console handles only; pipes and replaced stdin fall back."""
        try:
            import msvcrt

            handle = msvcrt.get_osfhandle(stream.fileno())
            api = ctypes.WinDLL('kernel32', use_last_error=True)
            signatures = {
                'GetConsoleMode': (
                    [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)],
                    wintypes.BOOL,
                ),
                'ReadConsoleW': (
                    [
                        wintypes.HANDLE,
                        ctypes.c_void_p,
                        wintypes.DWORD,
                        ctypes.POINTER(wintypes.DWORD),
                        ctypes.c_void_p,
                    ],
                    wintypes.BOOL,
                ),
                'OpenThread': (
                    [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD],
                    wintypes.HANDLE,
                ),
                'CancelSynchronousIo': ([wintypes.HANDLE], wintypes.BOOL),
                'CloseHandle': ([wintypes.HANDLE], wintypes.BOOL),
            }
            for name, (args, result) in signatures.items():
                function = getattr(api, name)
                function.argtypes, function.restype = args, result
            mode = wintypes.DWORD()
            if not api.GetConsoleMode(handle, ctypes.byref(mode)):
                status['fallback_reason'] = 'stdin is not a console input handle'
                return None
            status['input_mode'] = mode.value
            if not mode.value & 2:  # ENABLE_LINE_INPUT; do not change an owner's mode.
                status['fallback_reason'] = 'console is not in cooked line mode'
                return None
            status.update(
                backend='ReadConsoleW/event',
                checkpoint_seconds=CHECKPOINT_SECONDS,
                host_echo=bool(mode.value & 4),
                input_mode_changed=False,
            )
            return cls(api, handle, mode.value)
        except (OSError, ValueError, AttributeError, ImportError) as exc:
            status['fallback_reason'] = type(exc).__name__
            return None

    def read_line(self, cancelled):
        parts = []
        while not cancelled.is_set():
            buffer = ctypes.create_unicode_buffer(4096)
            count = wintypes.DWORD()
            # A console control event can complete a read successfully with no
            # characters and ERROR_OPERATION_ABORTED. Clear stale thread-local
            # last-error first; ordinary EOF must not inherit a previous 995.
            # getattr also keeps non-Windows native-adapter test doubles usable.
            getattr(ctypes, 'set_last_error', lambda value: None)(0)
            success = bool(self.api.ReadConsoleW(
                self.handle, buffer, len(buffer), ctypes.byref(count), None
            ))
            error = getattr(ctypes, 'get_last_error', lambda: 0)()
            self.read_observation = {
                'success': success,
                'characters_read': count.value,
                'last_error': error,
            }
            if error == 995 and (not success or not count.value):
                self.read_observation['classification'] = 'operation_aborted'
                raise KeyboardInterrupt
            if not success:
                self.read_observation['classification'] = 'read_error'
                raise OSError(error, 'ReadConsoleW failed')
            text = buffer[: count.value]
            if not text or (not parts and text.startswith('\x1a')):
                self.read_observation['classification'] = (
                    'empty_read' if not text else 'ctrl_z'
                )
                if parts:
                    break
                raise EOFError
            self.read_observation['classification'] = 'text'
            parts.append(text)
            if text.endswith('\n'):
                break
        if cancelled.is_set():
            raise KeyboardInterrupt
        # Windows WCHARs are UTF-16 units; combine pairs, retain lone units.
        text = (
            ''.join(parts)
            .encode('utf-16-le', 'surrogatepass')
            .decode('utf-16-le', 'surrogatepass')
        )
        if text.endswith('\n'):
            text = text[:-1]
            if text.endswith('\r'):
                text = text[:-1]
        return text

    def cancel(self, thread_id):
        handle = self.api.OpenThread(1, False, thread_id)  # THREAD_TERMINATE access
        if not handle:
            error = ctypes.get_last_error()
            self.cancel_observation = {
                'thread_id': thread_id,
                'open_thread': False,
                'api_success': None,
                'last_error': error,
            }
            return error
        self.cancel_observation = {
            'thread_id': thread_id,
            'open_thread': True,
            'api_success': None,
            'last_error': None,
        }
        try:
            success = bool(self.api.CancelSynchronousIo(handle))
            error = 0 if success else ctypes.get_last_error()
            self.cancel_observation.update(api_success=success, last_error=error)
            return error
        finally:
            self.cancel_observation['thread_handle_closed'] = bool(
                self.api.CloseHandle(handle)
            )


def _preserve_wait_interrupt(wait, *args):
    try:
        return wait(*args)
    except RuntimeError as exc:
        # SIGINT can arrive after Condition.wait releases its lock but before
        # its restoration handler starts. Event.wait then masks the interrupt
        # while exiting the condition. Preserve the signal for reader cleanup.
        if exc.args == ('release unlocked lock',) and isinstance(exc.__context__, KeyboardInterrupt):
            raise exc.__context__ from None
        raise


class _ReaderCompletion:
    """One worker, one waiting owner, one publication.

    An asynchronous KeyboardInterrupt can strand Event.wait's condition lock
    during entry. The worker would then block in Event.set and even cancellation
    would wait on that same lock. Here the worker only releases a pre-acquired
    lock. It never needs the waiting thread to unwind or release anything.
    """
    def __init__(self):
        self._wake = threading.Lock()
        self._wake.acquire()
        self._complete = False

    def set(self):
        self._complete = True
        self._wake.release()

    def is_set(self):
        return self._complete

    def wait(self, timeout):
        return self._complete or self._wake.acquire(timeout=timeout)


def _wait_for_reader(done, timeout):
    return _preserve_wait_interrupt(done.wait, timeout)


def read_console_line(backend, status):
    """Wait without spinning; check cancellation completion before reuse.

    A driver may reject cancellation. In that exceptional case report the
    incomplete native read, preserve KeyboardInterrupt, and prevent a second
    reader on the handle. No stdin Python buffer lock is held by the daemon.
    This failure remains a Windows acceptance failure, never success evidence.
    """
    prior = _unfinished.get(backend.handle)
    if prior is not None and not prior.is_set():
        raise EraError(
            'Previous Windows console input cancellation is incomplete.',
            code='E_CONSOLE',
        )
    done, cancelled = _ReaderCompletion(), threading.Event()
    result = {}

    def read():
        try:
            # Thread.start can be interrupted before its main-thread handshake
            # completes. A delayed worker must not acquire stdin after cancel.
            if cancelled.is_set():
                raise KeyboardInterrupt
            result['text'] = backend.read_line(cancelled)
        except BaseException as exc:
            result['error'] = exc
        finally:
            done.set()

    worker = threading.Thread(target=read, name='PyEmuera-console-line', daemon=True)
    _unfinished[backend.handle] = done
    start_completed, start_failed = False, False
    status.update(
        active=True, reader_completed=False, cancellation_requested=False,
        reader_start_completed=False,
    )
    try:
        # Thread.start also waits on a threading.Event for its startup handshake.
        _preserve_wait_interrupt(worker.start)
        start_completed = True
        status['reader_start_completed'] = True
        while not _wait_for_reader(done, CHECKPOINT_SECONDS):
            pass  # Every iteration blocked on the reader; Python checks signals.
        observation = getattr(backend, 'read_observation', None)
        if observation and observation['classification'] == 'empty_read':
            # The last empty read can follow earlier full-size chunks too.
            # Give delivery the same checkpoint before returning partial text;
            # absent a signal, preserve the prior partial-EOF/EOF contract.
            _empty_read_checkpoint(status)
        if 'error' in result:
            raise result['error']
        return result['text']
    except BaseException as exc:
        cancelled.set()
        if not start_completed:
            if isinstance(exc, KeyboardInterrupt):
                status['reader_start_uncertain'] = not done.is_set()
            elif worker.ident is None and not worker.is_alive():
                # A standard fresh Thread.start RuntimeError before creation is
                # different from asynchronous interruption of its handshake.
                start_failed = True
                status['reader_start_failed'] = type(exc).__name__
        if isinstance(exc, KeyboardInterrupt):
            status['state_at_interrupt'] = 'console_line_wait'
        status['cancellation_requested'] = not done.is_set() and not start_failed
        end = time.monotonic() + CANCEL_SECONDS
        while not start_failed and not done.is_set() and time.monotonic() < end:
            try:
                if worker.native_id is None:
                    status['cancellation_waiting_for_reader_start'] = True
                    _wait_for_reader(done, min(CHECKPOINT_SECONDS, max(0, end - time.monotonic())))
                    continue
                # Retrying handles the tiny gap before ReadConsoleW is pending.
                error = backend.cancel(worker.native_id)
                attempt = getattr(backend, 'cancel_observation', None)
                status.setdefault('cancel_attempts', []).append(
                    dict(attempt) if attempt is not None else {
                        'thread_id': worker.native_id,
                        'api_success': None,
                        'adapter_error': error,
                        'source': 'backend.cancel; no Win32 return observation',
                    }
                )
                if error:
                    status['cancel_error'] = error
                _wait_for_reader(done, min(CHECKPOINT_SECONDS, max(0, end - time.monotonic())))
            except KeyboardInterrupt:
                attempt = getattr(backend, 'cancel_observation', None)
                if attempt is not None:
                    status.setdefault('cancel_attempts', []).append(
                        {**attempt, 'interrupted_before_cancel_return': True}
                    )
                continue  # Preserve the first interruption and finish cleanup.
            except OSError as cancel_error:
                status['cancel_failure'] = {
                    'type': type(cancel_error).__name__,
                    'message': str(cancel_error),
                }
                # A host cancellation error must not replace the initial
                # interruption. Wait before another bounded cancellation try.
                try:
                    _wait_for_reader(done, min(CHECKPOINT_SECONDS, max(0, end - time.monotonic())))
                except KeyboardInterrupt:
                    continue
        raise
    finally:
        status.update(active=False, reader_completed=done.is_set())
        observation = getattr(backend, 'read_observation', None)
        if observation is not None:
            status['native_read'] = dict(observation)
        if done.is_set() or start_failed:
            _unfinished.pop(backend.handle, None)
        else:
            status['cleanup_incomplete'] = True
