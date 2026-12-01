# PyEmuera (Pamyura)

PyEmuera 3.1.0 · [日本語](README_ja.md)

PyEmuera is an independent Python implementation for running Emuera variants (ERB, ERH and CSV) in a terminal. Use it to play games, develop variants, replay inputs for testing, or connect an external tool. It uses Emuera1824+v24 as its compatibility reference.

## Run a variant

Download and extract `PyEmuera-3.1.0-runtime.zip` from [Releases](https://github.com/Meistertech-JP/PyEmuera/releases). You need Python 3.10 or later. On Windows, drag the variant folder containing `ERB` and `CSV` onto `Start_PyEmuera.bat`. From a terminal, run:

```sh
python PyEmuera.pyz "variant-folder"
```

Use `python3` if that is the command on your system. The standalone `PyEmuera.pyz` can run variants you already have. For source and tests, download `PyEmuera-3.1.0-source.zip`.

![Gameplay in a terminal](docs/images/gameplay-demo.webp)

## Changes in 3.1.0

- Compatibility fixes based on observed Emuera behavior cover expressions, arrays, control flow, input, and saving and loading.
- The runtime ZIP includes ZORKERB I and II.
- The JSONL API exposes session state, choices and variables and accepts player input.
- Reduced work during initialization, expression evaluation, and repeated operations. The effect varies by variant and input sequence.
- In fixed-route benchmarks, processing time fell by up to 25.9% compared with the previous release.

PyEmuera 3.1.0 is a CLI engine. It can manipulate certain bitmaps and sprites internally and displays text in the terminal. Image support in the JSONL API and a graphical front end are future development work. [Feature overview](docs/features.md)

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

You can also run PyEmuera on PyPy with a supported Python version. Its JIT can speed up calculation-heavy ERB programs and loops. The effect depends on the program and environment.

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

## Documentation

- [Command-line options](docs/cli.md) · [Features](docs/features.md) · [Compatibility (Japanese)](COMPATIBILITY_ja.md)
- [JSONL API](docs/jsonl-api.md) · [Changelog](CHANGELOG.md)
- [License](LICENSE) · [Third-party notices](THIRD_PARTY_NOTICES.md)

Run `python PyEmuera.pyz --help` to list options. From the source directory, `python run_pyemuera.py --help` also works. The [developer guide](README_DEVELOPERS_ja.md) covers tests and builds.

Report reproducible problems in [GitHub Issues](https://github.com/Meistertech-JP/PyEmuera/issues) with the PyEmuera version, OS, Python version, variant, and steps to reproduce.
