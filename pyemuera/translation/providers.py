"""Synchronous provider boundary for a bounded translation worker.

translate(profile, texts, *, context="", deadline=None, cancelled=None) returns
one string per input, in order. deadline is absolute time.monotonic() seconds.
cancelled is an optional threading.Event. A caller must also discard late jobs.
probe(profile) sends no translation. ProviderError.code/status are safe to log.
"""
from __future__ import annotations

from datetime import timezone
from email.utils import parsedate_to_datetime
import http.client
import json
import os
import shutil
import socket
import subprocess
import threading
import time
from urllib import error, request
from urllib.parse import urlsplit

from .profiles import Profile, ProviderError, is_loopback

DEEPL_BYTES = 128 * 1024
BATCH_SIZE = 16
MAX_RESPONSE = 2 * 1024 * 1024
NAMES = {"en": "English", "ja": "Japanese"}


def _json(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")


class _NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _remaining(deadline, cancelled):
    if cancelled is not None and cancelled.is_set():
        raise ProviderError("cancelled")
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise ProviderError("deadline")
    return remaining


def _headers(p):
    headers = {"Accept": "application/json", "Content-Type": "application/json"}
    if p.api_key_env:
        key = os.environ.get(p.api_key_env)
        if not key or not key.isascii() or any(ord(c) < 33 or ord(c) > 126 for c in key):
            raise ProviderError("auth")
        scheme = "DeepL-Auth-Key" if p.transport == "deepl" else "Bearer"
        headers["Authorization"] = scheme + " " + key
    return headers


def _retry_after(header):
    if not header:
        return 0.25
    try:
        if header.isdigit():
            return float(header)
        when = parsedate_to_datetime(header)
        if when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        return max(0, when.timestamp() - time.time())
    except (ValueError, OverflowError, TypeError):
        return 0.25


def _read_body(response, limit, deadline, cancelled, *, error_body=False):
    data = bytearray()
    while True:
        _remaining(deadline, cancelled)
        block = response.read1(min(65536, limit + 1 - len(data)))
        if not block:
            if response.length and not error_body:
                raise ProviderError("incomplete_response")
            return data
        data.extend(block)
        if len(data) > limit:
            if error_body:
                return b""
            raise ProviderError("response_too_large")


def _http_error(exc, deadline, cancelled):
    status = exc.code
    label = {401:"auth", 403:"auth", 404:"not_found", 408:"timeout", 429:"rate_limit",
             456:"quota"}.get(status, "http_error")
    if 300 <= status < 400:
        label = "redirect"
    if status in (500,502,503,504):
        label = "service_unavailable"
    # Only known error codes affect classification. Never expose remote prose.
    try:
        payload = json.loads(_read_body(exc.file, 8192, deadline, cancelled, error_body=True))
        code = payload["error"]["code"]
        if code in ("insufficient_quota", "billing_hard_limit_reached"):
            label = "quota"
        elif code in ("model_not_found", "unsupported_model"):
            label = "unsupported_model"
    except (ValueError, KeyError, IndexError, TypeError, RecursionError):
        pass
    return ProviderError(label, status)


# urllib's default HTTPS handler can allocate a trust store even for HTTP.
# Keep at most two openers per worker. Never cache requests, headers or bodies.
_transport = threading.local()


def _opener(base_url):
    if is_loopback(base_url):
        if not hasattr(_transport, "direct"):
            _transport.direct = request.build_opener(request.ProxyHandler({}), _NoRedirect)
        return _transport.direct
    proxies = request.getproxies()
    if getattr(_transport, "proxies", None) != proxies:
        _transport.remote = request.build_opener(request.ProxyHandler(proxies), _NoRedirect)
        _transport.proxies = proxies
    return _transport.remote


def _wire(p, path, payload, deadline, cancelled):
    opener = _opener(p.base_url)
    req = request.Request(p.base_url + path, data=payload, headers=_headers(p))
    for attempt in range(p.max_attempts):
        timeout = min(p.request_timeout_seconds, _remaining(deadline, cancelled))
        try:
            try:
                with opener.open(req, timeout=timeout) as resp:
                    data = _read_body(resp, MAX_RESPONSE, deadline, cancelled)
            except error.HTTPError as exc:
                with exc:
                    failure = _http_error(exc, deadline, cancelled)
                    delay = _retry_after(exc.headers.get("Retry-After"))
                if failure.code not in ("rate_limit","service_unavailable") or attempt+1 >= p.max_attempts:
                    raise failure from None
                if delay >= _remaining(deadline, cancelled):
                    raise failure from None
                if cancelled is None:
                    time.sleep(delay)
                elif cancelled.wait(delay):
                    raise ProviderError("cancelled") from None
                continue
        except (TimeoutError, socket.timeout):
            raise ProviderError("timeout") from None
        except error.URLError as exc:
            code = "timeout" if isinstance(exc.reason, TimeoutError) else "connection"
            raise ProviderError(code) from None
        except (OSError, http.client.HTTPException):
            raise ProviderError("connection") from None
        _remaining(deadline, cancelled)
        try:
            return json.loads(data.decode("utf-8"))
        except (ValueError, RecursionError):
            raise ProviderError("invalid_json") from None
    raise AssertionError("invalid retry budget")


def _text(value):
    if not isinstance(value,str):
        raise ProviderError("invalid_response")
    if not value.strip():
        raise ProviderError("empty_output")
    return value


def _choice(response, chat):
    try:
        choices = response["choices"]
        if not isinstance(choices,list) or len(choices)!=1 or not isinstance(choices[0],dict):
            raise ProviderError("invalid_response")
        choice = choices[0]
        if choice.get("index",0)!=0:
            raise ProviderError("invalid_response")
        reason = choice.get("finish_reason")
        if reason == "length":
            raise ProviderError("truncated")
        if reason == "content_filter":
            raise ProviderError("refusal")
        if reason != "stop":
            raise ProviderError("invalid_response")
        if chat:
            msg = choice["message"]
            if not isinstance(msg,dict) or msg.get("role","assistant")!="assistant":
                raise ProviderError("invalid_response")
            if msg.get("refusal"):
                raise ProviderError("refusal")
            if msg.get("tool_calls") or msg.get("function_call"):
                raise ProviderError("invalid_response")
            return _text(msg["content"])
        return _text(choice["text"])
    except (KeyError, TypeError, IndexError):
        raise ProviderError("invalid_response") from None


def _deepl(p, texts, context, deadline, cancelled):
    base = {"source_lang":p.source_lang.upper(), "target_lang":p.target_lang.upper()}
    if context:
        base["context"] = context
    if p.glossary_id:
        base["glossary_id"] = p.glossary_id
    # Plan before POSTing. Never replay a successful batch if a later one fails.
    # Segments within a single large input retain their source-unit index.
    batches, batch = [], []
    def fits(rows):
        return len(_json(dict(base,text=[text for _,text in rows]))) <= DEEPL_BYTES
    for index, original in enumerate(texts):
        rest = original
        while rest:
            segment = rest
            if not fits([(index,segment)]):
                lo, hi = 0, min(len(rest), DEEPL_BYTES)
                while lo < hi:
                    mid = (lo+hi+1)//2
                    if fits([(index,rest[:mid])]):
                        lo = mid
                    else:
                        hi = mid-1
                if not lo:
                    raise ProviderError("request_too_large")
                split = max(rest.rfind(c,0,lo) for c in ("\n","。","."," "))
                segment = rest[:split+1 if split >= lo//2 else lo]
            row = (index,segment)
            if batch and (len(batch)>=BATCH_SIZE or not fits([*batch,row])):
                batches.append(batch)
                batch = []
            batch.append(row)
            rest = rest[len(segment):]
    if batch:
        batches.append(batch)
    results = [""]*len(texts)
    for rows in batches:
        body = _json(dict(base,text=[text for _,text in rows]))
        response = _wire(p,"/v2/translate",body,deadline,cancelled)
        translations = response.get("translations") if isinstance(response,dict) else None
        if not isinstance(translations,list) or len(translations)!=len(rows):
            raise ProviderError("invalid_response")
        for (i,_), item in zip(rows,translations):
            results[i] += _text(item.get("text") if isinstance(item,dict) else None)
    return results


def _raw_prompt(p, text, context):
    if "<|plamo:" in text or "<|plamo:" in context:
        raise ProviderError("reserved_prompt_token")
    if p.prompt_profile == "plamo2_translate":
        if context:
            raise ProviderError("unsupported_context")
        try:
            names = dict(NAMES, **dict(p.language_names))
            src, dst = (names[v.lower()] for v in (p.source_lang, p.target_lang))
        except KeyError:
            raise ProviderError("unsupported_language") from None
        return (f"<|plamo:op|>dataset\ntranslation\n<|plamo:op|>input lang={src}\n{text}\n"
                f"<|plamo:op|>output lang={dst}\n")
    prefix = "<|plamo:tag|>dataset<|plamo:msg|>translation"
    if context:
        prefix += "<|plamo:tag|>context<|plamo:msg|>" + context
    return (prefix + f"<|plamo:tag|>input<|plamo:key|>lang<|plamo:val|>{p.source_lang}<|plamo:msg|>{text}"
            f"<|plamo:tag|>output<|plamo:key|>lang<|plamo:val|>{p.target_lang}<|plamo:msg|>")


def translate(profile: Profile, texts, *, context="", deadline=None, cancelled=None) -> list[str]:
    if (not isinstance(texts,(tuple,list)) or not all(isinstance(s,str) and s.strip() for s in texts)
            or not isinstance(context,str)):
        raise ProviderError("invalid_input")
    limit = time.monotonic()+profile.max_job_seconds
    if deadline is not None:
        limit = min(limit,deadline)
    _remaining(limit,cancelled)
    if profile.transport=="deepl":
        return _deepl(profile,texts,context,limit,cancelled)
    chat = profile.transport=="openai_chat"
    results = []
    for text in texts:
        body = {"model":profile.model}
        for key in ("temperature","max_tokens","max_completion_tokens","stop"):
            value = getattr(profile,key)
            if value is not None and value != ():
                body[key] = value
        if chat:
            system = profile.system_prompt.replace("{source_lang}",profile.source_lang).replace("{target_lang}",profile.target_lang)
            if context:
                system += "\nReference context:\n"+context
            body["messages"] = [{"role":"system","content":system},{"role":"user","content":text}]
        else:
            body["prompt"] = _raw_prompt(profile,text,context)
        path = "/v1/chat/completions" if chat else "/v1/completions"
        results.append(_choice(_wire(profile,path,_json(body),limit,cancelled),chat))
    return results


def _lms(exe, args, deadline):
    try:
        p = subprocess.run([exe,*args],stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,
                           stderr=subprocess.DEVNULL,shell=False,timeout=min(10,_remaining(deadline,None)))
        return p.returncode, p.stdout
    except (OSError,subprocess.TimeoutExpired):
        return -1, b""


def probe(profile: Profile, *, include_models=False) -> dict:
    """Inspect the selected endpoint. Model visibility does not prove inference."""
    deadline = time.monotonic()+profile.max_job_seconds
    if profile.transport=="deepl":
        rows = _wire(profile,"/v3/languages?resource=translate_text",None,deadline,None)
        if not isinstance(rows,list) or not rows:
            raise ProviderError("invalid_response")
        for row in rows:
            if (not isinstance(row,dict) or not isinstance(row.get("lang"),str)
                    or any(type(row.get(k)) is not bool for k in ("usable_as_source","usable_as_target"))):
                raise ProviderError("invalid_response")
        return {"source_languages":[r["lang"] for r in rows if r["usable_as_source"]],
                "target_languages":[r["lang"] for r in rows if r["usable_as_target"]]}
    management = {}
    if profile.transport=="openai_completions" and is_loopback(profile.base_url):
        exe = shutil.which("lms.exe" if os.name=="nt" else "lms")
        management["lms_available"] = bool(exe)
        if exe:
            def status():
                code,out = _lms(exe,["server","status","--json","--quiet"],deadline)
                try:
                    row=json.loads(out) if code==0 else {}
                    return row if isinstance(row,dict) and type(row.get("running")) is bool else {}
                except ValueError:
                    return {}
            row = status()
            if row.get("running") is False and profile.lms_start:
                port = urlsplit(profile.base_url).port or (443 if profile.base_url.startswith("https:") else 80)
                _lms(exe,["server","start","--port",str(port)],deadline)
                row = status()
            management["lms_server_running"] = row.get("running")
            management["lms_server_port"] = row.get("port") if type(row.get("port")) is int else None
    try:
        models = _wire(profile,"/v1/models",None,deadline,None)
    except ProviderError as exc:
        if management:
            return {**management,"http_ready":False,"model_available":None,"error":exc.code}
        raise
    rows = models.get("data") if isinstance(models,dict) else None
    if not isinstance(rows,list) or not all(isinstance(r,dict) and isinstance(r.get("id"),str) for r in rows):
        raise ProviderError("invalid_response")
    result = {**management,"http_ready":True,"model_available":any(row["id"]==profile.model for row in rows)}
    if include_models:
        # Keep the optional list within the JSONL response budget, even when ASCII-escaped.
        ids = (row["id"] for row in rows if 0 < len(row["id"]) <= 256 and row["id"].isprintable())
        models = []
        size = 0
        for model in ids:
            size += len(json.dumps(model)) + 1
            if size > 128 * 1024:
                break
            models.append(model)
        result["models"] = models
    return result
