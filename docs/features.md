# PyEmuera 3.2.0 features

[日本語](features_ja.md)

| Area | Supported operations |
| --- | --- |
| Variant runtime | Loads ERB, ERH, CSV and Emuera configuration. Runs event functions, expressions, arrays, control flow and text commands. Emuera1824+v24 is the reference. EE/EM-only extensions are outside scope. |
| Terminal | Text and keyboard input, including numeric, string and timed waits. Button labels can appear as text. GUI mouse input, fonts, pixel layout and audio are outside scope. |
| CLI graphics data | Selected off-screen bitmap and sprite operations cover creation, pixel access, drawing to memory, file I/O and metadata queries. Bitmap import supports uncompressed 24-bit BMP and non-interlaced 8-bit RGB or RGBA PNG within the decoder's limits. Bitmap export uses PNG. The terminal does not display those bitmaps or sprites. |
| Save files | JSON saves by default, with Emuera text and binary save options. The local overlay keeps new saves apart from the original files. Variant-specific save interoperability varies. |
| Development | `--check` checks loading and declarations. `--analysis` writes an analysis log. `--inputs` replays recorded inputs and `--record-inputs` records accepted inputs. |
| JSONL v1 | `--jsonl-api` exposes text, state, choices and variables over local process pipes. A tool submits input for a specific wait revision. [v1 protocol](jsonl-api.md) |
| JSONL v2 | `--jsonl-api --jsonl-version 2` publishes frames, text and image data over local process pipes. A graphical client measures fonts, draws the frame and sends keyboard or pointer input back to the game. [v2 protocol](gui-protocol.md) |
| Tk reference GUI | Run `python -m tools.reference_gui "variant-folder" --engine PyEmuera.pyz` from the extracted runtime ZIP. The GUI uses JSONL v2 to display text, images, sprites and backgrounds and handle keys, mouse input and menu actions. [GUI guide](gui-jsonl.md) |
| Translation | Set up DeepL Free or Pro, OpenAI, LM Studio (including PLaMo Translate), or another OpenAI-compatible API in the reference GUI. A separate translation process receives eligible screen text and sends it to the selected endpoint. [GUI setup](gui-jsonl.md) · [Translation protocol](translation-jsonl.md) |

Use `python PyEmuera.pyz --help` for CLI options. Save locations and examples are in the [saving guide](../README_en.md#saving-in-emuera-formats). See [INPUTMOUSEKEY on the CLI](cli-inputmousekey.md) for its terminal behavior and the [Emuera Compatibility Survey](https://github.com/Meistertech-JP/Emuera-Compatibility-Survey) for command-level observations.

## Verification scope

The formal CPython suite (pyz `72db8900…`) covered 4,290 tests per OS. Windows recorded 4,279 passes and 11 skips, Linux 4,263 passes and 27 skips. Neither run had failures or errors. One display comparison with Native Emuera skipped on both systems passed separately on an isolated Windows desktop.

On both Windows 10 and Linux, we ran the Tk client under CPython and PyPy and checked JPEG display, dialogue, combat, spell effects and the return to battle. The recorded pixel and game state checks used development build `0d22fcfc…`. We also tested translation settings and the translated text pane with local test services on both systems. The exact interactions tested varied by OS.

A separate check with build `e821a080…` covered a short route in the bundled ZORKERB I on Windows 10 with CPython 3.12.10 and PyPy 8.0.1 (Python 3.12.15).

Python requirements depend on the task:

| Task | Minimum / additional requirements |
| --- | --- |
| Run the CLI, zipapp or installed engine | Python 3.10; runtime has no third-party Python dependencies. |
| Use the reference GUI | Python 3.10, Tcl/Tk and a graphical display. |
| Run the product test suite and final test runner | Python 3.11; standard library. |
| Build the zipapp and release archives | Python 3.10; standard library. Building a wheel or source distribution uses the packaging tools, including `setuptools` 77 or later. |
| Replay Survey cases | Python 3.10 and the standard library for Survey replay modes; its `regression` mode requires Python 3.11 or later. |

The [GUI inventory](../dev/3.2.0/gui-inventory.jsonl) maps the v24 source to planned operations. `PLANNED` records the status when that plan was frozen. The [3.2.0 acceptance records](../dev/3.2.0/acceptance.jsonl) give the observed results, test environments and limits for each acceptance ID.
