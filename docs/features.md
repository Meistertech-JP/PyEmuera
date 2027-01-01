# PyEmuera 3.6.0 features

[日本語](features_ja.md)

PyEmuera 3.6.0 is a Python engine referencing Emuera1824+v24. Place the standalone `PyEmuera.pyz` beside the variant’s `ERB` and `CSV` directories and run `python PyEmuera.pyz` in an interactive terminal to open the GUI. Use `python PyEmuera.pyz --gui "variant-folder"` to open a game elsewhere. See the [GUI guide](gui-jsonl.md).

| Area | Supported operations |
| --- | --- |
| Variant runtime | Loads ERB, ERH, CSV and Emuera configuration. Runs event functions, expressions, arrays, control flow and text commands. Emuera1824+v24 is the reference. EE/EM-only extensions are outside scope. |
| GUI | Displays text, images, sprites and backgrounds. Handles buttons, mouse and keyboard input, saving and copying the original log, code reloads and macros. The settings dialog has 64 options on eight tabs. A separate dialog has seven debug settings. The interface defaults to Japanese and can switch to English. |
| GUI image updates | `asset.delta` supports changed RGBA8 spans and a solid-pixel representation when negotiated; optional `asset.zlib` compresses image-read chunks. The Tk client keeps fewer image references during updates. See [v2 protocol](gui-protocol.md). |
| Terminal | Use `--cli` or the existing positional game path. The CLI supports text and keyboard input, numeric, string and timed waits, and button labels as text. The terminal does not support GUI mouse interaction or pixel-based layout. Switching from the GUI restarts the game and loses unsaved progress. |
| CLI graphics data | Selected off-screen bitmap and sprite operations cover creation, pixel access, drawing to memory, file I/O and metadata queries. Bitmap import supports uncompressed 24-bit BMP and non-interlaced 8-bit RGB or RGBA PNG within the decoder's limits. Bitmap export uses PNG. The terminal does not display those bitmaps or sprites. |
| Save files | Saves use JSON by default. The CLI supports Emuera text and binary formats via `--save-format`. The local overlay keeps new saves apart from the original files. Variant-specific save interoperability varies. |
| Development | `--check` checks loading and declarations. `--analysis` writes an analysis log. `--inputs` replays recorded inputs and `--record-inputs` records accepted inputs. |
| JSONL v1 | `--jsonl-api` exposes text, state, choices and variables over local process pipes. A tool submits input for a specific wait revision. [v1 protocol](jsonl-api.md) |
| JSONL v2 | `--jsonl-api --jsonl-version 2` publishes frames, text and image data over local process pipes. A graphical client measures fonts, draws the frame and sends keyboard or pointer input back to the game. [v2 protocol](gui-protocol.md) |
| Image backend report | JSONL v2 hello may include `image_backend` (`GDI+` or `portable`), identifying the bitmap compositing path selected by the runtime. `--diagnose` reports this route separately from bitmap draw testing; route selection alone is not evidence that drawing works. |
| Translation | Use the **Translation** menu to set up DeepL Free or Pro, OpenAI, LM Studio (including PLaMo Translate), or another OpenAI-compatible API. Show, hide, detach, reattach or resize the pane and change its font and colors. [Translation protocol](translation-jsonl.md) |

The standalone pyz contains the GUI, runtime, translation service and sample profiles. The GUI launches the game runtime from the same archive. When you use translation, a separate child process sends eligible screen text to the selected endpoint. Interface preferences, translations and credentials stay out of game saves.

## Loading, expression evaluation and image updates

Version 3.5.0 skips unnecessary tokenization while checking possible function calls and reduces repeated work in ordinary local-variable lookup and expression evaluation. Synchronous communication between the GUI and runtime has also been revised.

For GUI image updates, a client that advertises `asset.delta` and uses viewport-scoped assets can receive changed byte spans for RGBA8 images. A solid-color image can be represented by applying one pixel across the image. When a client advertises `asset.zlib`, each image-read chunk can select a compressed representation. If a delta cannot be applied, the client reads the complete image; CRC32 and frame generations are checked before presentation. The Tk client retains fewer image references during continuous updates. See the [JSONL v2 protocol](gui-protocol.md) for formats and limits.

Workload varies with the amount and compressibility of image changes, OS, Python and Tk/GDI+. Large deltas or poorly compressible images can require more image-fetch and decompression work. These feature descriptions do not guarantee a particular whole-game FPS or a uniform speedup.


See the [CLI reference](cli.md) and `python PyEmuera.pyz --help` for launch options and save formats, [INPUTMOUSEKEY on the CLI](cli-inputmousekey.md) for terminal limitations and the [Emuera Compatibility Survey](https://github.com/Meistertech-JP/Emuera-Compatibility-Survey) for command-level observations.

## 3.6.0 verification

The release suite covers 4,461 IDs. We checked the GUI on Windows 10 and Alpine Linux under QEMU. See [Compatibility and measurements](validation.md) and [Platforms and fonts](platforms_en.md).

## Previous results (3.5.0)

The **4,423 release tests** for 3.5.0 include 4,290 from 3.2.0 and 133 additions. Another 22 tests characterize Python internals and are counted separately. Compatibility checks use observations from Emuera. Comparisons with 3.2.0 check for regressions. [Developer guide in Japanese](../README_DEVELOPERS_ja.md#製品の正式回帰)

On 13 December 2026, 4,413 tests passed and 10 were skipped on Windows 10 (CPython 3.12.10). On Alpine Linux (CPython 3.14.10), 4,393 passed and 30 were skipped. There were no failures or errors. Of the 4,423 tests, 4,383 passed on both systems and 40 applied to just one. The tested zipapp had SHA-256 `e0a5f2a3e62880334901c2ff3f51b90ad8a015161993a309bf3dda7513868bf6`. The distribution updates the bundled documentation. Its executable code and specification data match the tested build.

For both CPython and PyPy, all 2,898 main scenarios matched the recorded Emuera behavior within the tested scope on Windows. On Linux, 2,888 matched and 10 showed environment-specific differences. Using the pre-release build (pyz `353945e4…`), we rechecked 114 display and input scenarios, including 32 image cases, and retained results from earlier builds of this version for unaffected conditions. Some checks require a separate path such as the GUI. In `TWAITZERO01`, for example, Emuera remains in the forced wait without resuming on its own.

### What the game benchmarks cover

We compared 3.2.0 with a development build of 3.5.0 on Windows 10 with CPython 3.12.10. Each CLI run started a new process and used the same inputs for both versions. The table gives median elapsed times after excluding the first pair.

| Game | Inputs and pairs included | 3.2.0 | 3.5.0 development build |
| --- | --- | ---: | ---: |
| ZORKERB I | 8 inputs, 8 pairs | 2.60 s | 2.22 s |
| eratohoW | 81 inputs up to the next input request, 8 pairs | 62.85 s | 56.91 s |
| ZORKERB II | 7 inputs, 3 pairs | 3.38 s | 2.87 s |

These measurements cover specific VM paths. We did not repeat these runs on the distribution files or time complete playthroughs. ZORKERB II had a small sample, and its PyPy results were inconclusive on both systems.

We checked continuous drawing and both normal and skipped effects in the GUI. The number of frames shown and the last effect frame can vary with elapsed time. We evaluated fixed drawing sequences separately. High-entropy images may show no reduction in transfer size. Reusing rectangles gave inconsistent results, so we kept the existing drawing method. Compared with the preceding development build, some photo-like images took longer to update on Linux with PyPy, and some text-width requests took longer on Windows when limited to two logical processors.

On Windows, incoming messages can wake the GUI, reducing the CPU time spent checking an empty queue. When two regions change far apart in an image, Tk can skip converting the rows between them. The transfer code now samples more parts of each large chunk before deciding whether to compress it.

[Graphics requirements for PyPy on Linux](gui-jsonl.md)

### Verification records for 3.2.0

The formal CPython suite (pyz `72db8900…`) covered 4,290 tests per OS. Windows recorded 4,279 passes and 11 skips, Linux 4,263 passes and 27 skips. Neither run had failures or errors. One display comparison with Native Emuera skipped on both systems passed separately on an isolated Windows desktop.

On both Windows 10 and Linux, we ran the Tk client under CPython and PyPy and checked JPEG display, dialogue, combat, spell effects and the return to battle. The recorded pixel and game state checks used development build `0d22fcfc…`. We also tested translation settings and the translated text pane with local test services on both systems. The exact interactions tested varied by OS.

A separate check with build `e821a080…` covered a short route in the bundled ZORKERB I on Windows 10 with CPython 3.12.10 and PyPy 8.0.1 (Python 3.12.15).

The [3.2.0 GUI inventory](../dev/3.2.0/gui-inventory.jsonl) maps the v24 source to planned operations. `PLANNED` records the status when that plan was frozen. The [3.2.0 acceptance records](../dev/3.2.0/acceptance.jsonl) give the observed results, test environments and limits for each acceptance ID.

## Requirements

| Task | Minimum / additional requirements |
| --- | --- |
| Run the CLI, zipapp or installed engine | Python 3.10; runtime has no third-party Python dependencies. |
| Use the GUI | Python 3.10 or later, Tkinter, Tcl/Tk and a graphical display. Use the standalone pyz or a source checkout. |
| Run the product test suite and final test runner | Python 3.11; standard library. |
| Build the zipapp and release archives | Python 3.10; standard library. Building a wheel or source distribution uses the packaging tools, including `setuptools` 77 or later. |
| Replay Survey cases | Python 3.10 and the standard library for Survey replay modes; its `regression` mode requires Python 3.11 or later. |

The 3.2.0 baseline measurement on Linux PyPy used system Tcl/Tk 8.6.17 because the bundled Tcl failed to load. Check that `pypy3 -m tkinter` opens a window with your chosen interpreter.

## 3.5.0 candidate test record (12 December 2026)

On 12 December 2026 we ran all 4,404 release tests with the same `PyEmuera.pyz` (SHA-256 prefix `623e6328`). On Windows, CPython 3.12.10 passed 4,394 tests, including one separate run with the original Emuera executable, and skipped 10. On Linux, CPython 3.14.10 passed 4,377 tests and skipped 27. Neither run had failures or errors. All 114 tests added since 3.2.0 passed on both platforms, including five for GUI message handling.

### CLI timing for the bundled ZORKERB I

We replayed the same eight inputs on 3.2.0 (`091f916d`) and the previous candidate (`f6f46e8a`), timing each new process from launch to exit. The host was a Windows 10 PC with a Ryzen 7 5800X. Alpine Linux 3.24.4 ran in QEMU with four virtual CPUs. Within each environment, we alternated the order of the two versions, excluded the first pair and measured eight more pairs.

| Environment | 3.2.0 median | 3.5.0 median | Time saved | 95% interval |
| --- | ---: | ---: | ---: | ---: |
| Windows CPython 3.12.10 | 2672 ms | 2305 ms | 13.5% | 9.6% to 18.6% |
| Linux CPython 3.14.10 | 2852 ms | 2508 ms | 12.4% | 9.2% to 15.7% |
| Windows PyPy 8.0.1 | 4787 ms | 4788 ms | 3.6% | -9.5% to 7.8% |
| Linux PyPy 8.1.1 | 5479 ms | 5242 ms | 2.8% | -1.9% to 22.2% |

Time saved uses the median of the paired ratios and can differ from the ratio of the two medians. The intervals use 20,000 bootstrap resamples of pairs. Both CPython runs were faster. Both PyPy intervals include zero, so the effect on PyPy is inconclusive. This short route does not measure GUI rendering or establish a ranking between operating systems.
