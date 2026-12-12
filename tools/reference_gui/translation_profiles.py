"""Reference GUI profiles and endpoint-bound credential names."""
import hashlib
import json
import os
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

from .wire import BUNDLED_PROFILES, credential_provider

ENGINES = ("deepl_free", "deepl_pro", "openai", "plamo", "lm_studio", "compatible")
FORMATS = {"chat": "generic_translation", "raw2": "plamo2_translate", "raw3": "plamo3_translate"}


def template(engine, form=None):
    if engine in ("deepl_free", "deepl_pro"):
        data = read_profile(BUNDLED_PROFILES / "deepl-free.json")
        if engine == "deepl_pro":
            data.update(id="deepl-pro", base_url="https://api.deepl.com")
        return data
    if engine == "openai":
        return read_profile(BUNDLED_PROFILES / "openai.json")
    if engine == "plamo" or form in ("raw2", "raw3"):
        name = "local-plamo2" if form == "raw2" else "local-plamo3"
        return read_profile(BUNDLED_PROFILES / (name + ".json"))
    return {"id": engine, "transport": "openai_chat", "base_url": "http://127.0.0.1:1234/v1",
            "source_lang": "ja", "target_lang": "en", "model": ""}


def engine_for(profile):
    official = credential_provider(profile)
    if official:
        if profile["transport"] == "deepl":
            return "deepl_free" if official[0] == "DeepL Free" else "deepl_pro"
        return "openai" if profile["transport"] == "openai_chat" else "compatible"
    if profile["transport"] == "deepl":
        return "deepl_free"
    if profile["transport"] == "openai_completions" and profile["id"].startswith("local-plamo"):
        return "plamo"
    return "lm_studio" if profile["id"] == "lm_studio" else "compatible"


def form_for(profile):
    if profile.get("transport") != "openai_completions":
        return "chat"
    return "raw3" if profile.get("prompt_profile") == "plamo3_translate" else "raw2"


def scoped_key_name(profile):
    url = urlsplit(profile["base_url"])
    port = url.port or (443 if url.scheme == "https" else 80)
    path = url.path.rstrip("/").removesuffix("/v1")
    scope = json.dumps([profile["transport"], url.scheme, url.hostname, port, path], ensure_ascii=True)
    return "PYEMUERA_TRANSLATION_" + hashlib.sha256(scope.encode()).hexdigest()[:32].upper()


def key_name(profile):
    official = credential_provider(profile)
    name = profile.get("api_key_env")
    scoped = scoped_key_name(profile)
    if name and name.upper().startswith("PYEMUERA_TRANSLATION_") and name != scoped:
        raise ValueError("Invalid credential scope")
    return name or (official[1] if official else scoped)


def read_profile(path):
    # Bundled resources may be Traversables inside the running zipapp.
    if isinstance(path, (str, os.PathLike)):
        path = Path(path)
    with path.open("rb") as stream:
        raw = stream.read(1024 * 1024)
        if len(raw) == 1024 * 1024:
            raise ValueError("Profile too large")
    result = json.loads(raw.decode("utf-8-sig"))
    if not isinstance(result, dict):
        raise ValueError("Invalid profile")
    return result


def write_profile(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2) + "\n"
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
        try:
            stream.write(payload.encode("utf-8"))
            stream.close()
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)
