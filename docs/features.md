# PyEmuera 3.1.0 features

[日本語](features_ja.md)

| Area | CLI support |
| --- | --- |
| Variant runtime | Loads ERB, ERH, CSV and Emuera configuration. Runs event functions, expressions, arrays, control flow and text commands. Emuera1824+v24 is the reference. EE/EM-only extensions are outside scope. |
| Terminal | Text and keyboard input, including numeric, string and timed waits. Button labels can appear as text. GUI mouse input, fonts, pixel layout and audio are outside scope. |
| Graphics data | Selected off-screen bitmap and sprite operations cover creation, pixel access, drawing to memory, file I/O and metadata queries. Bitmap import supports uncompressed 24-bit BMP and non-interlaced 8-bit RGB or RGBA PNG within the decoder's limits. Bitmap export uses PNG. The terminal does not display those bitmaps or sprites. |
| Save files | JSON saves by default, with Emuera text and binary save options. The local overlay keeps new saves apart from the original files. Variant-specific save interoperability varies. |
| Development | `--check` checks loading and declarations. `--analysis` writes an analysis log. `--inputs` replays recorded inputs and `--record-inputs` records accepted inputs. |
| External tools | The [JSONL API](jsonl-api.md) exposes text, state, choices and variables over process pipes. It accepts input at a specific wait revision. |

Use `python PyEmuera.pyz --help` for CLI options. Save locations and examples are in the [Japanese usage guide](../README_ja.md#起動オプション). See [INPUTMOUSEKEY on the CLI](cli-inputmousekey.md) for its unsupported-operation behavior and the [Emuera Compatibility Survey](https://github.com/Meistertech-JP/Emuera-Compatibility-Survey) for command-level observations.
