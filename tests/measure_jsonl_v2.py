"""Measure the fixed A12 short trace against a specified runtime, without VM hooks."""

import argparse
import base64
from collections import Counter
import ctypes
import hashlib
import json
import os
from pathlib import Path
import platform
import statistics
import sys
import time
import unittest

import test_jsonl_v2_process as wire


SOURCE = """
A = GCREATE(7, 8, 8)
A = GCLEAR(7, 0xFFFF0000)
A = SPRITECREATE("icon", 7, 0, 0, 8, 8)
HTML_PRINT "<img src='icon'>"
REPEAT 17
  PRINTBUTTON "Continue", 7
  PRINTL
  INPUT
REND
QUIT
"""


class CountingPeer(wire.Peer):
    def read(self):
        self.output_bytes = self.output_lines = self.longest_line = 0
        try:
            for line in self.proc.stdout:
                self.output_bytes += len(line)
                self.output_lines += 1
                self.longest_line = max(self.longest_line, len(line))
                self.lines.put(json.loads(line))
        finally:
            self.lines.put(None)


def resident_bytes(proc):
    if os.name == "nt":
        from ctypes import wintypes

        class MemoryCounters(ctypes.Structure):
            _fields_ = [("size", wintypes.DWORD), ("page_faults", wintypes.DWORD)] + [
                (name, ctypes.c_size_t) for name in (
                    "peak_working_set", "working_set", "peak_paged", "paged",
                    "peak_nonpaged", "nonpaged", "pagefile", "peak_pagefile")]

        get_info = ctypes.WinDLL("psapi", use_last_error=True).GetProcessMemoryInfo
        get_info.argtypes = (wintypes.HANDLE, ctypes.POINTER(MemoryCounters), wintypes.DWORD)
        get_info.restype = wintypes.BOOL
        counters = MemoryCounters()
        counters.size = ctypes.sizeof(counters)
        if not get_info(int(proc._handle), ctypes.byref(counters), counters.size):
            raise ctypes.WinError(ctypes.get_last_error())
        return counters.working_set
    status = Path(f"/proc/{proc.pid}/status")
    if status.is_file():
        for line in status.read_text().splitlines():
            if line.startswith("VmRSS:"):
                return int(line.split()[1]) * 1024
    return None


def measure(engine):
    case = unittest.TestCase()
    wire.CLI = [sys.executable, "-B", "-S", str(engine)]
    started = time.perf_counter()
    try:
        p = CountingPeer(case, SOURCE)
        hello = p.seen[0]
        case.assertTrue(p.attach()["ok"])
        waiting = p.event("input.requested")
        first_wait_ms = (time.perf_counter() - started) * 1000
        created = next(m for m in p.seen if m.get("event") == "asset.created" and m["asset_id"] == "g:7")
        response = p.call("asset.read", dict(asset_id=created["asset_id"],
                                             asset_revision=created["asset_revision"], offset=0, length=256))
        pixels = base64.b64decode(response["result"]["data"], validate=True)
        case.assertEqual(pixels, bytes((255, 0, 0, 255)) * 64)
        first_event_count = len(p.seen)
        memory = [resident_bytes(p.proc)]
        latencies = []
        for _ in range(16):
            begin = time.perf_counter()
            result = p.call("input.submit", {"input_id": waiting["input_id"],
                                             "value": {"type": "integer", "value": "7"}})
            case.assertTrue(result["ok"])
            waiting = p.event("input.requested")
            latencies.append((time.perf_counter() - begin) * 1000)
            memory.append(resident_bytes(p.proc))
        changes = [m for m in p.seen[first_event_count:] if m.get("event") in
                   ("asset.changed", "asset.created", "asset.deleted")]
        case.assertEqual(changes, [])
        begin = time.perf_counter()
        case.assertTrue(p.call("shutdown")["ok"])
        case.assertEqual(p.proc.wait(timeout=4), 0)
        shutdown_ms = (time.perf_counter() - begin) * 1000
        p.reader.join(timeout=2)
        case.assertFalse(p.reader.is_alive())
        # Include terminal records received after the shutdown acknowledgement.
        while not p.lines.empty():
            message = p.lines.get_nowait()
            if message is not None:
                p.seen.append(message)
        case.assertEqual(p.output_lines, len(p.seen))
        case.assertLessEqual(p.longest_line, hello["limits"]["max_line_bytes"])
        events = Counter(m["event"] for m in p.seen if m["type"] == "event")
        payloads = [m for m in p.seen if m.get("result", {}).get("encoding") == "base64"
                    and "data" in m["result"]]
        case.assertEqual(len(payloads), 1)
        return {
            "python": platform.python_version(), "platform": platform.platform(),
            "engine": engine.name, "engine_file_sha256": hashlib.sha256(engine.read_bytes()).hexdigest(),
            "engine_artifact": "zipapp" if engine.suffix == ".pyz" else "source entry point",
            "fixture_sha256": hashlib.sha256(SOURCE.encode()).hexdigest(),
            "host": "synthetic 320x120, 96 DPI, 9 pixels per character",
            "output_bytes": p.output_bytes, "output_lines": p.output_lines,
            "largest_output_line_bytes": p.longest_line, "event_counts": dict(events),
            "advertised_limits": hello["limits"], "asset_downloads": len(payloads),
            "downloaded_rgba_bytes": len(pixels), "subsequent_asset_events": len(changes),
            "spawn_to_first_wait_ms": first_wait_ms, "submit_to_next_wait_ms": latencies,
            "median_submit_to_next_wait_ms": statistics.median(latencies), "shutdown_to_exit_ms": shutdown_ms,
            "working_set_at_input_boundaries_bytes": memory,
            "working_set_change_bytes": memory[-1] - memory[0] if memory[0] is not None else None,
        }
    finally:
        case.doCleanups()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("engine", type=Path, help="path to PyEmuera.pyz or run_pyemuera.py")
    args = parser.parse_args()
    print(json.dumps(measure(args.engine.resolve(strict=True)), indent=2))
