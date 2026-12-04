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
| Tk reference GUI | Run `python -m tools.reference_gui "variant-folder"` from the extracted runtime ZIP to play in a window. Rendering and clicks were verified on Windows 10 with CPython 3.12.10 and Tk 8.6.15. [GUI guide](gui-jsonl.md) |
| Translation | Set up DeepL Free or Pro, OpenAI, LM Studio (including PLaMo Translate), or another OpenAI-compatible API in the reference GUI. A separate translation process receives eligible screen text and sends it to the selected endpoint. [GUI setup](gui-jsonl.md) · [Translation protocol](translation-jsonl.md) |

Use `python PyEmuera.pyz --help` for CLI options. Save locations and examples are in the [saving guide](../README_en.md#saving-in-emuera-formats). See [INPUTMOUSEKEY on the CLI](cli-inputmousekey.md) for its terminal behavior and the [Emuera Compatibility Survey](https://github.com/Meistertech-JP/Emuera-Compatibility-Survey) for command-level observations.

The [GUI inventory](../dev/3.2.0/gui-inventory.jsonl) maps the v24 source to planned operations. `PLANNED` records the status when that plan was frozen. The [3.2.0 acceptance records](../dev/3.2.0/acceptance.jsonl) give the observed results, test environments and limits for each acceptance ID.
