"""Immutable, JSON-configurable translation settings (Python 3.10+).

Job workers call parse_profile(mapping) on configure and keep that instance.
Provider errors have a stable .code and an optional integer .status; neither
contains service response bodies or credential values.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, fields
import hashlib
import ipaddress
import json
import re
from urllib.parse import urlsplit, urlunsplit


class ProviderError(Exception):
    def __init__(self, code: str, status: int | None = None):
        super().__init__(code)
        self.code = code
        self.status = status


CHAT_PROMPT = ("Translate the user's text from {source_lang} to {target_lang}. "
               "Return only the translation. Keep placeholders, numbers and line breaks.")
PROMPTS = {"deepl": {"deepl"}, "openai_chat": {"generic_translation"},
           "openai_completions": {"plamo2_translate", "plamo3_translate"}}


@dataclass(frozen=True)
class Profile:
    id: str
    transport: str
    base_url: str
    model: str = ""
    prompt_profile: str = ""
    api_key_env: str | None = None
    source_lang: str = "ja"
    target_lang: str = "en"
    # Extra PLaMo 2 language codes and their model-card prompt names.
    language_names: tuple[tuple[str, str], ...] = ()
    request_timeout_seconds: float = 45
    max_job_seconds: float = 90
    max_attempts: int = 1
    system_prompt: str = CHAT_PROMPT
    temperature: float | None = None
    stop: tuple[str, ...] = ()
    max_tokens: int | None = None
    max_completion_tokens: int | None = None
    glossary_id: str = ""
    lms_start: bool = False

    def fingerprint(self):
        settings = asdict(self)
        # A credential is resolved only for the individual request.
        settings.pop("api_key_env")
        data = json.dumps(settings, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        return hashlib.sha256(data.encode("utf-8")).hexdigest()


def _url(value, transport):
    if not isinstance(value, str) or not value.isascii() or re.search(r"[\s\\\x00-\x1f\x7f]", value):
        raise ProviderError("invalid_profile")
    try:
        url = urlsplit(value)
        port = url.port
        host = url.hostname
    except ValueError:
        raise ProviderError("invalid_profile") from None
    if (not host or url.username is not None or url.password is not None or "?" in value or "#" in value
            or url.scheme not in ("https", "http") or port == 0):
        raise ProviderError("invalid_profile")
    path = url.path.rstrip("/")
    version = "/v2" if transport == "deepl" else "/v1"
    path = path.removesuffix(version)
    if re.search(r"/v\d+$", path):
        raise ProviderError("invalid_profile")
    return urlunsplit((url.scheme, url.netloc, path, "", ""))


def is_loopback(url):
    host = urlsplit(url).hostname
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def parse_profile(mapping) -> Profile:
    if not isinstance(mapping, dict) or set(mapping) - {f.name for f in fields(Profile)}:
        raise ProviderError("invalid_profile")
    opts = dict(mapping)
    transport = opts.get("transport")
    if not isinstance(transport, str) or transport not in PROMPTS:
        raise ProviderError("invalid_profile")
    opts.setdefault("prompt_profile", {"deepl":"deepl", "openai_chat":"generic_translation",
                                      "openai_completions":"plamo2_translate"}[transport])
    if not isinstance(opts["prompt_profile"], str) or opts["prompt_profile"] not in PROMPTS[transport]:
        raise ProviderError("invalid_profile")
    raw = transport == "openai_completions"
    if raw:
        opts.setdefault("temperature", 0)
        opts.setdefault("stop", ["<|plamo:op|>"] if opts["prompt_profile"] == "plamo2_translate"
                        else ["<|plamo:tag|>", "<|plamo:bos|>"])
    stop = opts.get("stop", [])
    if not isinstance(stop, (list, tuple)) or len(stop) > 4 or any(not isinstance(s,str) or not s for s in stop):
        raise ProviderError("invalid_profile")
    opts["stop"] = tuple(stop)
    names = opts.get("language_names", ())
    if isinstance(names, dict):
        names = tuple(names.items())
    if not isinstance(names, (tuple, list)):
        raise ProviderError("invalid_profile")
    normalized_names = {}
    for pair in names:
        if not isinstance(pair, (tuple, list)) or len(pair) != 2:
            raise ProviderError("invalid_profile")
        code, name = pair
        if (not isinstance(code, str) or not re.fullmatch(r"[A-Za-z]{2,8}(?:-[A-Za-z0-9]{1,8})*", code)
                or not isinstance(name, str) or not re.fullmatch(r"[A-Za-z][A-Za-z() -]{0,79}", name)
                or code.lower() in normalized_names):
            raise ProviderError("invalid_profile")
        normalized_names[code.lower()] = name
    if names and opts["prompt_profile"] != "plamo2_translate":
        raise ProviderError("invalid_profile")
    opts["language_names"] = tuple(sorted(normalized_names.items()))
    opts["base_url"] = _url(opts.get("base_url"), transport)
    try:
        p = Profile(**opts)
    except TypeError:
        raise ProviderError("invalid_profile") from None
    for v in (p.id, p.source_lang, p.target_lang, p.system_prompt):
        if not isinstance(v,str) or not v.strip():
            raise ProviderError("invalid_profile")
    if not all(re.fullmatch(r"[A-Za-z]{2,8}(?:-[A-Za-z0-9]{1,8})*", v) for v in (p.source_lang,p.target_lang)):
        raise ProviderError("invalid_profile")
    if not isinstance(p.model,str) or (transport != "deepl" and not p.model.strip()):
        raise ProviderError("invalid_profile")
    if p.api_key_env is not None and (not isinstance(p.api_key_env,str) or
                                      not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*",p.api_key_env)):
        raise ProviderError("invalid_profile")
    if transport == "deepl" and not p.api_key_env:
        raise ProviderError("invalid_profile")
    if p.api_key_env and p.base_url.startswith("http:") and not is_loopback(p.base_url):
        raise ProviderError("insecure_auth")
    if type(p.max_attempts) is not int or p.max_attempts not in (1,2) or type(p.lms_start) is not bool:
        raise ProviderError("invalid_profile")
    for value in (p.request_timeout_seconds,p.max_job_seconds):
        if type(value) not in (int,float) or not 0 < value <= 86400:
            raise ProviderError("invalid_profile")
    if p.temperature is not None and (type(p.temperature) not in (int,float) or not 0 <= p.temperature <= 2):
        raise ProviderError("invalid_profile")
    for limit in (p.max_tokens,p.max_completion_tokens):
        if limit is not None and (type(limit) is not int or limit < 1):
            raise ProviderError("invalid_profile")
    if (p.max_tokens and p.max_completion_tokens) or (raw and p.max_completion_tokens):
        raise ProviderError("invalid_profile")
    if not isinstance(p.glossary_id,str) or (p.glossary_id and transport!="deepl"):
        raise ProviderError("invalid_profile")
    if transport=="deepl" and any(v is not None for v in (p.max_tokens,p.max_completion_tokens,p.temperature)):
        raise ProviderError("invalid_profile")
    if p.lms_start and (not is_loopback(p.base_url) or transport!="openai_completions"):
        raise ProviderError("invalid_profile")
    return p
