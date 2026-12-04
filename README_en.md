# PyEmuera (Pamyura)

PyEmuera 3.2.0 · [日本語](README_ja.md)

PyEmuera is an independent Python implementation for running Emuera variants (ERB, ERH and CSV). Use it to play games in a terminal or window, develop variants, replay inputs for testing, or connect an external tool. It uses Emuera1824+v24 as its compatibility reference.

## Run a variant

Extract `PyEmuera-3.2.0-runtime.zip`. You need Python 3.10 or later. On Windows, drag the variant folder containing `ERB` and `CSV` onto `Start_PyEmuera.bat`. From a terminal, run:

```sh
python PyEmuera.pyz "variant-folder"
```

Run the command from the extracted directory and replace `variant-folder` with the path to your variant. Use `python3` if that is the command on your system. For terminal play, you can also use the standalone `PyEmuera.pyz`. For source and tests, download `PyEmuera-3.2.0-source.zip`.

![Gameplay in a terminal](docs/images/gameplay-demo.webp)

## Graphical display and translation in 3.2.0

Terminal play requires no Tk installation. Both terminal play and the GUI work offline with translation turned off. To play in a window, run the following command from the extracted runtime ZIP on a system with Tcl/Tk and a graphical display. The reference GUI connects to the game over JSONL v2 to display images and buttons. Rendering and clicks were verified on Windows 10 with CPython 3.12.10 and Tk 8.6.15.

```sh
python -m tools.reference_gui "variant-folder" --engine PyEmuera.pyz
```

On first launch, choose **PyEmuera → 表示言語 → English**. Then choose **Translation → Translation settings…** to set up DeepL Free or Pro, OpenAI, LM Studio (including PLaMo Translate), or your own OpenAI-compatible endpoint. Enabling translation sends eligible screen text to the selected service. Translations appear in a separate pane and the game receives the original input and button values. Use an existing API key or enter one for this session. On Windows and Linux, you can also save a key. The GUI asks before replacing an existing value. [Translation setup and first connection to PLaMo](docs/gui-jsonl.md)

External tools use `--jsonl-api` for the v1 state, choices and input API, or `--jsonl-api --jsonl-version 2` for graphical frames and input. Both communicate over local standard input and output. Start the translation service independently with `--translation-jsonl`.

The portable JPEG decoder converts CMYK and YCCK using a 16-point-per-axis calibration measured independently through the Windows color translation API. It uses integer arithmetic for four-dimensional simplex interpolation and the final 8-bit conversion. [ICC profile specification](https://www.color.org/icc-1_specification/) · [Windows color translation API](https://learn.microsoft.com/en-us/windows/win32/api/icm/nf-icm-translatecolors)

## Changes in 3.1.0

- Compatibility fixes based on observed Emuera behavior cover expressions, arrays, control flow, input, and saving and loading.
- The runtime ZIP includes ZORKERB I and II.
- The JSONL API exposes session state, choices and variables and accepts player input.
- Reduced work during initialization, expression evaluation, and repeated operations. The effect varies by variant and input sequence.
- In fixed-route benchmarks, 3.1.0 reduced processing time by up to 25.9% compared with 3.0.0.

![Real-time wireframe rendering in ERB](docs/images/wireframe-demo.webp)

## Bundled games

[ZORKERB r30](https://github.com/Meistertech-JP/ZORKERB/releases/tag/r30) ports Infocom's Zork I and II to ERB. On Windows, double-click `ZORKERB-I.bat` or `ZORKERB-II.bat`. You can also select a game by folder from the extracted runtime. Enter `0` at its title screen to start a new game. In-game commands are in English.

```sh
python PyEmuera.pyz ZORKERB-I
python PyEmuera.pyz ZORKERB-II
python PyEmuera.pyz sample --inputs sample/replay.txt --no-wait
```

The third command replays the Pamyura Walkbook sample. See the ZORKERB [notices](examples/zorkerb/THIRD_PARTY_NOTICES.md) and [sources](examples/zorkerb/docs/SOURCES.md) for the port and the original stories. The runtime ZIP includes shared documents and licenses under `zorkerb/`.

From the source ZIP, run the same engine with `examples/zorkerb/ZORKERB-I` or `examples/zorkerb/ZORKERB-II` as the variant path. The original documents under `examples/zorkerb/` describe the standalone r30 package. Use the root `SHA256SUMS.txt` to verify the source ZIP contents and the r30 release to verify the upstream checksum list.

## PyPy

For terminal play, you can also use PyPy with a supported Python version. Its JIT can speed up calculation-heavy ERB programs and loops. The effect depends on the program and environment.

```sh
pypy3 PyEmuera.pyz "variant-folder"
```

[BadAppleERB v1.0.0](https://github.com/Meistertech-JP/BadAppleERB/releases/tag/v1.0.0) reconstructs the Bad Apple!! silhouettes in ERB and draws them as text in a 79-column by 24-row terminal. Its 6,573 frames span 3 minutes 39.1 seconds on a 30 fps timeline. The published Windows and Linux bundles ship with PyEmuera 3.0.0 and PyPy 8.0.1 (Python 3.12.15).

With PyEmuera 3.1.0, the full time-synchronized playback averaged **29.4 fps with PyPy 8.0.1** and **5.9 fps with CPython 3.12.10** in an 80×25 Windows 10 ConPTY terminal.

## Smartphones

Use a smartphone terminal with Python 3.10 or later. Run `python PyEmuera.pyz "variant-folder"` (or use `python3`) with the same pyz as on a PC. The terminal app needs access to the variant files and permission to write saves.

## Saving in Emuera formats

PyEmuera can write Emuera text and binary saves. Start the variant with either command and save from within the game.

```sh
python PyEmuera.pyz "variant-folder" --save-format emuera-text
python PyEmuera.pyz "variant-folder" --save-format emuera-binary
```

Emuera-format saves go in the variant's `.pyemuera/native-saves` directory. PyEmuera uses JSON saves by default and can load existing Emuera saves. Include the `.pyemuera` directory when backing up a variant.

Saving settings from the GUI writes `emuera.config` or `debug/debug.config` in the variant folder. Edited key macros are saved in `macro.txt`. Closing the debug window can write `debug/watchlist.csv` and `debug/console.log`. The GUI's optional `--record` file contains the game protocol exchange, including displayed content, input and host replies.

## Documentation

- [Command-line options](docs/cli.md) · [Features](docs/features.md) · [Compatibility (Japanese)](COMPATIBILITY_ja.md)
- [JSONL API v1](docs/jsonl-api.md) · [Changelog](CHANGELOG.md)
- [License](LICENSE) · [Third-party notices](THIRD_PARTY_NOTICES.md)

Run `python PyEmuera.pyz --help` to list options. From the source directory, `python run_pyemuera.py --help` also works. The [developer guide](README_DEVELOPERS_ja.md) covers tests and builds.

Report reproducible problems in [GitHub Issues](https://github.com/Meistertech-JP/PyEmuera/issues) with the PyEmuera version, OS, Python version, variant, and steps to reproduce.
