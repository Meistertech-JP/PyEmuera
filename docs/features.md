# PyEmuera 3.5.0 features

[日本語](features_ja.md)

Version 3.5.0 is in development. Place `PyEmuera.pyz` alongside the variant's `ERB` and `CSV` directories and run `python PyEmuera.pyz` in an interactive terminal to open the bundled GUI. To open a game elsewhere, run `python PyEmuera.pyz --gui "variant-folder"`. [GUI guide](gui-jsonl.md)

| Area | Supported operations |
| --- | --- |
| Variant runtime | Loads ERB, ERH, CSV and Emuera configuration. Runs event functions, expressions, arrays, control flow and text commands. Emuera1824+v24 is the reference. EE/EM-only extensions are outside scope. |
| GUI | Displays text, images, sprites and backgrounds. Handles buttons, mouse and keyboard input, saving and copying the original log, code reloads and macros. The settings dialog has 64 options on eight tabs. A separate dialog has seven debug settings. The interface defaults to Japanese and can switch to English. |
| Terminal | Use `--cli` or the existing positional game path. The CLI supports text and keyboard input, numeric, string and timed waits, and button labels as text. GUI mouse interaction, pixel layout and audio playback are unavailable. Switching from the GUI restarts the game and loses unsaved progress. |
| CLI graphics data | Selected off-screen bitmap and sprite operations cover creation, pixel access, drawing to memory, file I/O and metadata queries. Bitmap import supports uncompressed 24-bit BMP and non-interlaced 8-bit RGB or RGBA PNG within the decoder's limits. Bitmap export uses PNG. The terminal does not display those bitmaps or sprites. |
| Save files | Saves use JSON by default. The CLI supports Emuera text and binary formats via `--save-format`. The local overlay keeps new saves apart from the original files. Variant-specific save interoperability varies. |
| Development | `--check` checks loading and declarations. `--analysis` writes an analysis log. `--inputs` replays recorded inputs and `--record-inputs` records accepted inputs. |
| JSONL v1 | `--jsonl-api` exposes text, state, choices and variables over local process pipes. A tool submits input for a specific wait revision. [v1 protocol](jsonl-api.md) |
| JSONL v2 | `--jsonl-api --jsonl-version 2` publishes frames, text and image data over local process pipes. A graphical client measures fonts, draws the frame and sends keyboard or pointer input back to the game. [v2 protocol](gui-protocol.md) |
| Translation | Use the **Translation** menu to set up DeepL Free or Pro, OpenAI, LM Studio (including PLaMo Translate), or another OpenAI-compatible API. Show, hide, detach, reattach or resize the pane and change its font and colors. [Translation protocol](translation-jsonl.md) |

The standalone pyz contains the GUI, runtime, translation service and sample profiles. The GUI launches the game runtime from the same archive. When you use translation, a separate child process sends eligible screen text to the selected endpoint. Interface preferences, translations and credentials stay out of game saves.

See the [CLI reference](cli.md) and `python PyEmuera.pyz --help` for launch options and save formats, [INPUTMOUSEKEY on the CLI](cli-inputmousekey.md) for terminal limitations and the [Emuera Compatibility Survey](https://github.com/Meistertech-JP/Emuera-Compatibility-Survey) for command-level observations.

## Verification scope

The 3.5.0 regression suite contains the 4,290 tests from 3.2.0 plus 123 additions, for **4,413 tests**. A separate `characterization` suite covers 22 internal behaviors. These counts describe the test inventory. Pass and skip totals are reported separately for each OS. Compatibility checks use recorded Emuera observations as the reference. Comparisons with 3.2.0 check for regressions. [Developer guide in Japanese](../README_DEVELOPERS_ja.md#製品の正式回帰)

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

## Results for the 3.5.0 candidate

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
