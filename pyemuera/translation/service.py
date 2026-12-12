"""pyemuera.translation.1 stdin/stdout service. Only the writer touches stdout."""
from __future__ import annotations

import json
import os
from pathlib import Path
import queue
import sys
import threading
import time

from . import PROTOCOL_VERSION
from .jobs import TranslationService
from .profiles import ProviderError
from . import providers


def _translate(profile, text, context, deadline, cancel):
    values = providers.translate(profile, [text], context=context, deadline=deadline, cancelled=cancel)
    if len(values) != 1:
        raise ProviderError("invalid_response")
    return values[0]


def serve(profile=None, *, stdin=None, stdout=None):
    source = stdin if stdin is not None else getattr(sys.stdin, "buffer", sys.stdin)
    dest = stdout if stdout is not None else sys.stdout
    try:
        fd = sys.stdout.fileno() if stdout is None else None
    except (AttributeError, OSError):
        fd = None
    outgoing = queue.Queue(maxsize=256)
    disconnected = threading.Event()

    def send(message):
        if disconnected.is_set():
            return
        try:
            outgoing.put_nowait(dict(protocol=PROTOCOL_VERSION, **message))
        except queue.Full:
            disconnected.set()

    def write():
        while True:
            message = outgoing.get()
            if message is None:
                return
            try:
                line = json.dumps(message, ensure_ascii=True, separators=(",", ":")) + "\n"
                if fd is None:
                    dest.write(line)
                    dest.flush()
                else:
                    data = memoryview(line.encode("ascii"))
                    while data:
                        data = data[os.write(fd, data):]
            except (OSError, ValueError):
                disconnected.set()
                return

    writer = threading.Thread(target=write, daemon=True, name="translation-jsonl-writer")
    writer.start()
    # Probing uses the same HTTP capacity as translation. A stuck synchronous
    # call retains its slot until it returns, even after its job has expired.
    http_slot = threading.Lock()

    def translate(selected, text, context, deadline, cancel):
        while not cancel.is_set():
            left = deadline - time.monotonic()
            if left <= 0:
                raise ProviderError("deadline_exceeded")
            if http_slot.acquire(timeout=min(.05, left)):
                try:
                    return _translate(selected, text, context, deadline, cancel)
                finally:
                    http_slot.release()
        raise ProviderError("cancelled")

    service = TranslationService(send, translate)
    gate = threading.Lock()
    probing = {}
    last_probe = {}

    def response(req_id, result=None, error=None):
        if error:
            send({"type":"error", "id":req_id, "ok":False, "error":{"code":error}})
        else:
            send({"type":"result", "id":req_id, "ok":True, "result":result})

    def inspect(req_id, selected, generation, include_models):
        try:
            if not http_slot.acquire(blocking=False):
                raise ProviderError("provider_busy")
            try:
                result = providers.probe(selected, include_models=include_models)
            finally:
                http_slot.release()
            error = None
        except Exception as exc:
            result = None
            error = exc.code if isinstance(exc, ProviderError) else "probe_failed"
        with gate:
            if probing and not service.closed:
                if generation == service.generation:
                    last_probe.update({"generation":str(generation), "result":result, "error":error})
                    response(req_id, result, error)
                else:
                    response(req_id, error="profile_changed")
                probing.clear()

    try:
        if profile is not None:
            config = profile if isinstance(profile,dict) else json.loads(Path(profile).read_text(encoding="utf-8-sig"))
            service.configure({"profile":config})
        send({"type":"hello", "methods":["configure","observe","submit","cancel","get_status","probe","shutdown"],
              **service.status()})
        while not disconnected.is_set():
            line = source.readline(1048577)
            if not line:
                break
            req_id = None
            try:
                newline = b"\n" if isinstance(line,bytes) else "\n"
                if len(line)>1048576:
                    while line and not line.endswith(newline):
                        line = source.readline(1048577)
                    raise ProviderError("request_too_large")
                req = json.loads(line)
                if not isinstance(req,dict):
                    raise ProviderError("invalid_request")
                req_id = req.get("id")
                if type(req_id) not in (int,str) or (isinstance(req_id,str) and len(req_id)>256):
                    req_id = None
                    raise ProviderError("invalid_id")
                if req.get("protocol",PROTOCOL_VERSION)!=PROTOCOL_VERSION:
                    raise ProviderError("protocol_mismatch")
                params=req.get("params",{})
                if not isinstance(params,dict):
                    raise ProviderError("invalid_params")
                method=req.get("method")
                if method=="shutdown":
                    service.close()
                    with gate:
                        if probing:
                            response(probing.pop("id"),error="cancelled")
                    response(req_id,{"closed":True})
                    break
                if method=="get_status":
                    with gate:
                        result=dict(service.status(),probing=bool(probing),
                                    probe=last_probe.copy() if last_probe.get("generation")==str(service.generation) else None)
                elif method=="probe":
                    with gate:
                        include_models = params.get("include_models", False)
                        if type(include_models) is not bool:
                            raise ProviderError("invalid_params")
                        if not service.profile:
                            raise ProviderError("not_configured")
                        if probing:
                            raise ProviderError("probe_busy")
                        probing["id"]=req_id
                        threading.Thread(target=inspect,args=(req_id,service.profile,service.generation,include_models),
                                         daemon=True).start()
                    continue
                elif method in ("configure","observe","submit","cancel"):
                    result=getattr(service,method)(params)
                else:
                    raise ProviderError("unknown_method")
                response(req_id,result)
            except ProviderError as exc:
                response(req_id,error=exc.code)
            except (ValueError, UnicodeError, TypeError, RecursionError):
                response(req_id,error="invalid_request")
    except (OSError, ValueError, ProviderError) as exc:
        response(None,error=exc.code if isinstance(exc,ProviderError) else "invalid_profile")
        return 2
    finally:
        service.close()
        try:
            outgoing.put(None,timeout=.25)
        except queue.Full:
            disconnected.set()
        writer.join(timeout=.5)
    return int(disconnected.is_set() or writer.is_alive())
