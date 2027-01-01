# Compatibility, measurements and development for PyEmuera 3.6.0

[日本語](../COMPATIBILITY_ja.md) · [Platforms and fonts](platforms_en.md) · [CLI](cli.md) · [GUI protocol](gui-protocol.md)

## What was tested

The **4,461 release tests** retain all 4,423 IDs from 3.5.0 and add 38. Another 22 tests of Python internals are counted separately.

| CPython | Pass | Skip | Fail | Error |
|---|---:|---:|---:|---:|
| Windows 10 / 3.12.10 | 4,451 | 10 | 0 | 0 |
| Alpine Linux (QEMU) / 3.14.10 | 4,431 | 30 | 0 | 0 |

Both systems passed 4,421 tests. Another 30 passed only on Windows and 10 only on Linux. No test was skipped on both systems. Separate targeted PyPy checks passed 63 on Windows and 62 on Linux, with one Linux skip and no failures or errors.

The SHA-256 of the zipapp used for the full suite was `8b5a60f764d2f1477ca81da5d490c1c20c517621a8964beace4276b5ffff7eb5`. The distributed archive differs in documentation and compression. We carried the results forward after checking that executable code, specifications and test assets match. The [Survey 1.4.0](https://github.com/Meistertech-JP/Emuera-Compatibility-Survey/releases/tag/v1.4.0) history identifies both builds and records individual results.

On Linux with PyPy, the Tk client’s game subprocess requests a thread switch interval of at most 1 ms while a frame with new or updated images awaits acknowledgment. Actual response times depend on the workload and interpreter. The subprocess restores its previous setting when no such frames remain. CLI runs, standalone JSONL sessions and translation services keep their own settings.

## Comparison with Emuera 1.824+v24

We revisited all ten Linux environment differences using real Tk windows on CPython and PyPy. All ten matched the reference observations on Windows. Eight matched on Alpine Linux. Two tests of the font command and expression still depend on Arial, which was unavailable on the Linux guest. Glyphs and metrics depend on installed fonts.

We also ran 14 terminal cases involving variables, expressions and control flow on Windows CPython. All matched the 3.5.0 observations. Eight could be checked directly against Emuera in the terminal. The other six retain separate evidence from alternative routes. Including prior observations, 2,898 main cases on Windows and 2,896 on Linux match within their recorded scope. These totals include inherited decisions. The [Survey](https://github.com/Meistertech-JP/Emuera-Compatibility-Survey) keeps the original observations and records which checks were repeated.

These counts apply to each interpreter, with no unresolved cases in the recorded scope. We separately reran 31 related conditions on Alpine Linux with PyPy (29 in Tk and two on the CLI). They cover 26 exact outputs, four diagnostic stops and one timed wait. They do not increase the main scenario count.

## Saves and input

We exchanged saves in both directions with Emuera, checking built-in arrays and two characters' names and flags in text saves, and user-defined character data in binary saves. Unsaved fields returned to their defaults. Text export has limits for user-defined character variables. Changing the format takes effect at the next launch and leaves existing files unconverted. Text and binary use the same slots. Back up your files before saving to an existing slot.

We tested composition events in Tk and delivery after committing Japanese text. Physical IMEs and input devices vary and were not individually tested.

## Display updates and performance

The VM avoids redundant variable, array and declared type lookups. JSONL v2 normally encodes a display patch once. Near the size threshold it still checks the patch body, retries without image deltas when necessary and falls back to a full snapshot. The line limit and event order are unchanged. In internal image tests on Linux with PyPy, acknowledgments arrived sooner, but the entire update sequence did not always finish sooner. Results depend on the workload and system.

## Reproduce a build or run the suite

For byte-for-byte reproduction, extract the distributed source ZIP into an empty directory. Use CPython 3.12.10 (zlib 1.3.1) on Windows or CPython 3.14.10 (zlib 1.4) on Alpine Linux. The scripts use DEFLATE level 9. With zlib-ng, archive hashes can differ even when extracted files match. The release suite requires Python 3.11 or later. For tests that use the original observations, set `SURVEY_REPO` to the absolute path of the extracted Survey root. Tk tests require a display. Run the following from the project root with fresh output paths.

```console
python -B tools/build_pyz.py --out PyEmuera.pyz
python -X utf8 -B tools/run_final_tests_r47.py --pyz PyEmuera.pyz --suite release --out ../test-result/release.json
python -B tools/build_release_archives.py --out ../release-dist
```

The GUI, runtime and optional translation service communicate across process boundaries. Use the [JSONL interface](jsonl-api.md) for integrations. See the [project license](../LICENSE) and [bundled notices](../licenses/) for redistribution terms. The distribution does not include the fonts or internal workloads used for validation.
