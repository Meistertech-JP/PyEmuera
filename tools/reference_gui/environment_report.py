"""Collect and preview a privacy-limited environment report.

This module does not import the game engine or Tk at import time. Collection
uses only standard-library runtime facts and a small, documented host adapter.
"""
from __future__ import annotations

import json
import hashlib
import os
import platform
import re
import struct
import sys
import tempfile
from pathlib import Path


_UNKNOWN = "未確認 / Not verified"
_PRIVATE_TEXT = re.compile(r"(?i)(https?://|\\\\|(?:[a-z]:\\)|api[_ -]?key|token|password|credential)")
_IDENTIFIER = re.compile(r"\A[a-zA-Z0-9][a-zA-Z0-9._+-]{0,79}\Z")
_FIELDS = (
    ("product", "PyEmuera"), ("build", "ビルド識別情報 / Build identifier"),
    ("pyz_sha256", "実行中pyzのSHA-256 / Running pyz SHA-256"),
    ("os", "OS"), ("python", "Python"), ("tcl_tk", "Tcl/Tk"),
    ("font", "フォント / Font"), ("drawing", "描画 / Rendering"),
    ("communication", "通信 / Communication"), ("compression", "圧縮 / Compression"),
    ("gui", "GUI"), ("file", "ファイル / File access"),
    ("translation", "翻訳 / Translation"),
)


def _safe_font_report(host):
    """Read only the host's documented, user-visible font summary."""
    method = getattr(host, "font_report", None) if host is not None else None
    if not callable(method):
        return _UNKNOWN
    try:
        value = method()
    except Exception:
        return _UNKNOWN
    if not isinstance(value, dict):
        return _UNKNOWN
    # Host contract: these values are short display labels, never file paths,
    # URLs, settings dumps, or raw Tcl/engine objects.
    allowed = ("requested", "selected", "resolved", "reason", "language")
    result = {}
    for key in allowed:
        item = value.get(key)
        if (isinstance(item, str) and item and len(item) <= 160
                and not _PRIVATE_TEXT.search(item) and "/" not in item and "\\" not in item):
            result[key] = item
    return result or _UNKNOWN


def _tk_version(root=None):
    """Read an existing Tk root, or probe Tcl only without loading Tk."""
    try:
        if root is not None:
            interp = root.tk
            return {"available": True,
                    "tcl": str(interp.call("info", "patchlevel")),
                    "tk": str(interp.call("package", "present", "Tk"))}
        import tkinter
        interp = tkinter.Tcl()
        tcl = str(interp.call("info", "patchlevel"))
        # `package require Tk` can create a window. Without a caller-owned Tk
        # root, do not load Tk; its version and usability remain unverified.
        return {"available": True, "tcl": tcl, "tk": _UNKNOWN}
    except Exception as exc:
        # Keep the exception type only; messages may contain local paths.
        return {"available": False, "detail": type(exc).__name__}


def _file_write_probe(game):
    result = {"save_directory_access": _UNKNOWN, "save_write_tested": False}
    try:
        with tempfile.TemporaryFile(mode="w+b"):
            result["temporary_file"] = True
    except OSError:
        result["temporary_file"] = False
    if isinstance(game, Path):
        # Permission hint only. Never touch a game file from diagnostics.
        try:
            folder = game / ".pyemuera"
            if not folder.exists():
                folder = game
            result["save_directory_access"] = folder.is_dir() and os.access(folder, os.W_OK)
        except OSError:
            pass
    return result


def _compression_report():
    try:
        import zlib
    except (ImportError, OSError):
        return {"zlib": "利用不可 / Unavailable"}
    return {"zlib": zlib.ZLIB_VERSION, "runtime": zlib.ZLIB_RUNTIME_VERSION}


def _drawing_backend(root):
    if root is None:
        return _UNKNOWN
    try:
        if root.winfo_exists():
            # The 3.6.0 reference GUI renders through Tk PhotoImage and its
            # standard PPM/PNG decoders; no optional imaging package is used.
            return "Tk PhotoImage (built-in PPM/PNG)"
    except Exception:
        pass
    return _UNKNOWN


def _pyz_digest():
    """Hash the running zipapp without including its filename or location."""
    try:
        candidate = Path(sys.argv[0])
        if candidate.suffix.lower() != ".pyz" or not candidate.is_file():
            return _UNKNOWN
        digest = hashlib.sha256()
        with candidate.open("rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(block)
        return digest.hexdigest()
    except (OSError, ValueError):
        return _UNKNOWN


def collect(app=None, *, version="3.6.0", build=None, backend=None):
    """Return a JSON-safe report. Optional values are supplied by the parent.

    ``app`` is a host adapter, not an engine object. Only ``host.font_report``
    and a short allowlist of public GUI facts are read. No settings, paths,
    environment variables, URLs, credentials, or game data are collected.
    """
    try:
        os_label = platform.system() or _UNKNOWN
        os_version = platform.release() or _UNKNOWN
    except (OSError, RuntimeError):
        os_label = os_version = _UNKNOWN
    try:
        machine = platform.machine() or _UNKNOWN
    except (OSError, RuntimeError):
        machine = _UNKNOWN
    implementation = platform.python_implementation()
    python = f"{implementation} {platform.python_version()} ({struct.calcsize('P') * 8}-bit)"

    caps = getattr(app, "capabilities", ()) if app is not None else ()
    if not isinstance(caps, (set, frozenset, list, tuple)):
        caps = ()
    safe_caps = {x for x in caps if isinstance(x, str) and x in {
        "client.attach", "get_state", "display.subscribe", "display.snapshot",
        "frame.ack", "input.submit", "input.edit", "host.reply", "diagnostic.editor",
        "asset.describe", "asset.read", "input.key", "input.pointer", "get_variable",
    }}
    root = getattr(app, "root", None) if app is not None else None
    try:
        gui_state = "Tk GUI active / Tk GUI稼働中" if root is not None and root.winfo_exists() else _UNKNOWN
    except Exception:
        gui_state = _UNKNOWN
    host = getattr(app, "host", None) if app is not None else None
    if app is not None:
        backend = getattr(app, "image_backend", None)
    notification = getattr(getattr(app, "runtime", None), "receive_notifications", None)
    digest = _pyz_digest()
    translation = {"providers": ["DeepL", "OpenAI-compatible", "LM Studio"],
                   "enabled": _UNKNOWN, "configured_session": _UNKNOWN}
    if isinstance(getattr(app, "translation_enabled", None), bool):
        translation.update(enabled=app.translation_enabled,
                           configured_session=getattr(app, "translation_generation", None) is not None)

    if build is None and app is not None:
        candidate = getattr(app, "build_identifier", None)
        if isinstance(candidate, str) and _IDENTIFIER.fullmatch(candidate):
            build = candidate
    if not isinstance(version, str) or not _IDENTIFIER.fullmatch(version):
        version = _UNKNOWN
    if not isinstance(build, str) or not _IDENTIFIER.fullmatch(build):
        build = digest[:16] if digest != _UNKNOWN else _UNKNOWN
    report = {
        "schema": "pyemuera-environment-report-v1",
        "collection": "実測値と未確認を区別 / Observed values are separated from unverified items",
        "items": {
            "product": version if isinstance(version, str) and version else _UNKNOWN,
            "build": build if isinstance(build, str) and build else _UNKNOWN,
            "os": {"name": os_label, "release": os_version, "architecture": machine},
            "python": python,
            "tcl_tk": _tk_version(root),
            "font": _safe_font_report(host),
            "drawing": {"display": _drawing_backend(root),
                        "bitmap_route": backend if backend in ("GDI+", "portable") else _UNKNOWN,
                        "draw_tested": False},
            "pyz_sha256": digest,
            "communication": {
                "jsonl_v2": "確認済 / Available" if {"client.attach", "get_state"} <= safe_caps else _UNKNOWN,
                "session_capabilities": sorted(safe_caps),
                "receive_notifications": notification if type(notification) is bool else _UNKNOWN,
            },
            "compression": _compression_report(),
            "gui": gui_state,
            "file": _file_write_probe(getattr(app, "game", None)),
            "translation": translation,
        },
        "privacy": "絶対パス、環境変数、キー、URL、ゲーム本文、翻訳原文、個人設定は収集しません。外部送信しません。\n"
                   "Absolute paths, environment variables, keys, URLs, game text, translation input, and personal settings are not collected. Nothing is sent externally.",
    }
    return report


def _display_lines(report, language):
    items = report.get("items", {})
    labels = {
        "ja": dict(_FIELDS),
        "en": {"product": "PyEmuera", "build": "Build identifier",
               "pyz_sha256": "Running pyz SHA-256", "os": "OS",
               "python": "Python", "tcl_tk": "Tcl/Tk", "font": "Font",
               "drawing": "Rendering", "communication": "Communication",
               "compression": "Compression", "gui": "GUI", "file": "File access",
               "translation": "Translation"},
    }[language]
    lines = []
    for key, _ in _FIELDS:
        lines.append(f"{labels[key]}: {json.dumps(items.get(key, _UNKNOWN), ensure_ascii=False, sort_keys=True)}")
    lines.extend(("", str(report.get("privacy", ""))))
    return "\n".join(lines)


def show_report(app):
    """Show a bilingual preview; save only after an explicit file selection."""
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk

    language = "en" if getattr(app, "ui_language", "ja") == "en" else "ja"
    report = collect(app)
    root = app.root
    title = "Environment report" if language == "en" else "実行環境レポート"
    window = tk.Toplevel(root)
    window.title(title)
    window.transient(root)
    window.geometry("760x520")
    frame = ttk.Frame(window, padding=10)
    frame.pack(fill="both", expand=True)
    heading = ("Review the collected information before saving. Nothing is sent."
               if language == "en" else "保存前に収集内容を確認してください。外部送信は行いません。")
    ttk.Label(frame, text=heading, wraplength=720).pack(anchor="w", pady=(0, 8))
    text = tk.Text(frame, wrap="word", height=22)
    scroll = ttk.Scrollbar(frame, orient="vertical", command=text.yview)
    text.configure(yscrollcommand=scroll.set)
    text.pack(side="left", fill="both", expand=True)
    scroll.pack(side="right", fill="y")
    text.insert("1.0", _display_lines(report, language))
    text.configure(state="disabled")
    buttons = ttk.Frame(window, padding=(10, 0, 10, 10))
    buttons.pack(fill="x")

    def save():
        path = filedialog.asksaveasfilename(
            parent=window, title="Save report" if language == "en" else "レポートを保存",
            defaultextension=".json", filetypes=[("JSON", "*.json")],
        )
        if not path:
            return
        try:
            with open(path, "x", encoding="utf-8", newline="\n") as stream:
                json.dump(report, stream, ensure_ascii=False, indent=2, sort_keys=True)
                stream.write("\n")
        except FileExistsError:
            messagebox.showerror(title, "File already exists." if language == "en" else "ファイルが既に存在します。別名を選んでください。", parent=window)
        except OSError:
            messagebox.showerror(title, "Could not save the file." if language == "en" else "ファイルを保存できませんでした。", parent=window)

    ttk.Button(buttons, text="Save JSON" if language == "en" else "JSON保存", command=save).pack(side="right")
    ttk.Button(buttons, text="Close" if language == "en" else "閉じる", command=window.destroy).pack(side="right", padx=6)
    return window
