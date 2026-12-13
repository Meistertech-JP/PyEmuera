# PyEmuera (Pamyura)

[日本語](README_ja.md) · [Releases](https://github.com/Meistertech-JP/PyEmuera/releases) · [Changelog](CHANGELOG.md)

PyEmuera runs Emuera games (variants) in Python. PyEmuera targets compatibility with Emuera 1.824+v24. Extensions specific to EE and EM are outside its scope.

PyEmuera 3.5.0 opens the graphical interface by default for interactive play. It supports images, mouse controls and keyboard input.

![Playing the bundled sample with the English interface in PyEmuera 3.5.0](docs/images/pyemuera-350-en.png)

## Start a game

**Put `PyEmuera.pyz` in your game folder and double-click it** to start the GUI. On Windows, follow these steps.

1. **Install Python**
   Use [Python for Windows](https://www.python.org/downloads/windows/) 3.10 or later with Tcl/Tk. If you already have Python, make sure Windows opens `.pyz` files with a Python installation that includes Tk.
2. **Copy one file**
   Get `PyEmuera.pyz` from [Releases](https://github.com/Meistertech-JP/PyEmuera/releases) or extract it from the runtime ZIP. Place it beside the game's `ERB` and `CSV` folders. You can keep `Emuera.exe`. The GUI is built in, so you can leave out the separate `tools` and `examples` folders required by the 3.2.0 reference GUI.
3. **Double-click `PyEmuera.pyz`**
   If a folder picker appears, select the folder containing the game's `ERB` directory. The interface starts in Japanese. Choose **PyEmuera → 表示言語 → English** to switch languages.

Saving game settings or macros updates files shared with Emuera. Try a copy of your game first.

On Linux, install Python and Tkinter, then run `python3 PyEmuera.pyz` in the game folder. To check for Tk support, run `python -m tkinter` (`python3 -m tkinter` on Linux) and look for a small test window.

## Translate on-screen text

Choose **PyEmuera → 表示言語 → English**, then **Translation → Translation settings…**. Select DeepL Free or Pro, OpenAI, LM Studio (including PLaMo Translate), or your own OpenAI-compatible API. Choose the languages and supply the endpoint, model and API key as needed. Check the connection and enable translation to translate eligible text automatically.

Drag the divider above the translation pane to resize it. Under **Translation**, you can hide the pane, detach it and reattach it. **Translation appearance…** controls the font, size and colors. Hiding the pane leaves the service running. Stop translation in the settings to stop sending text.

Right-click text to translate a specific line. Use Shift + right-click while waiting to advance a message. During `INPUTMOUSEKEY`, the game receives the right-click. Translation leaves the original text, player input, button values and saves unchanged.

Ordinary play works offline. Translation sends eligible text, including any names displayed in it, to the selected endpoint. Remote services require internet access. Use an existing API key or enter one for this session. If you choose to save a key, Windows stores it in your user environment and Linux uses a private plain-text file in your settings directory. The GUI asks before replacing an existing value. Programs running as the same user can read saved keys. [Translation setup](docs/gui-jsonl.md)

<details>
<summary>View translation settings and examples</summary>

These screenshots use sample text and prepared translations.

![Translation service setup](docs/screenshots/translation-setup.png)

![Docked translation panel](docs/screenshots/translation-docked.png)

![Separate translation window](docs/screenshots/translation-detached.png)

</details>

## Use the terminal or open another game folder

In the extracted runtime directory, replace `variant-folder` with the path to your game. The first command opens the GUI. The second runs in the terminal.

```sh
python PyEmuera.pyz --gui "variant-folder"
python PyEmuera.pyz --cli "variant-folder"
```

The existing `python PyEmuera.pyz "variant-folder"` command and dropping a game folder onto `Start_PyEmuera.bat` on Windows both start the terminal version. With no arguments, interactive startup looks for a game and opens a folder picker if needed. It falls back to the terminal if Tk or a display is unavailable. Redirecting standard input or output also selects terminal mode.

Choose **PyEmuera → Restart in CLI** at an ordinary input prompt to start the game over in a terminal. Cancel is the default. If you confirm, you lose unsaved progress. The option may be unavailable when a game requires mouse input or other GUI features.

## What's new in 3.5.0

- The standalone archive contains the GUI, runtime and translation profiles. The GUI talks to the runtime over JSONL v2. Translation runs in its own process.
- The eight settings tabs follow Emuera's layout. Debug settings have a separate dialog. The interface language and translation pane preferences are stored separately from the game.
- Loading skips redundant function searches. Expression evaluation takes a shorter path for ordinary local variables. See the [optimization trials in Japanese](dev/3.5.0/P2_ja.md) for the individual measurements.
- Terminal play, JSONL v1 and v2, analysis and replay remain available. See [features and limits](docs/features.md).
- The GUI answers text width requests sooner. Image transfers can send just the changes or a single fill color and apply lossless compression when it saves space. On Windows, GDI+ backs up a smaller region for rollback. Tk updates can convert just the changed rows.
- On Windows, incoming messages can wake the GUI. For images with two distant groups of changed rows, Tk can skip converting the unchanged rows in between. The engine samples several parts of a chunk to decide whether to compress it.

In a full RASTERB run with the same inputs on Windows 10 and CPython 3.12.10, the game reported 25.84 fps with the 3.2.0 reference GUI and 34.81 fps with the 3.5.0 GUI. These are single runs, not monitor refresh rates. Average GUI process CPU use went from 19.0% to 42.0% of one logical processor. Throughput and CPU use depend on the game and environment.

<details>
<summary>View graphics and settings</summary>

![Images and sprites](docs/screenshots/graphics.png)

![Eight tabs for game settings](docs/screenshots/settings.png)

![Separate debug settings](docs/screenshots/debug.png)

</details>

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

For the GUI, test the same interpreter with `pypy3 -m tkinter`. On Linux, use a PyPy build with working Tk bindings and matching Tcl/Tk libraries and script files. A working CPython Tk installation alone is insufficient.

[BadAppleERB v1.0.0](https://github.com/Meistertech-JP/BadAppleERB/releases/tag/v1.0.0) reconstructs the Bad Apple!! silhouettes in ERB and draws them as text in a 79-column by 24-row terminal. Its 6,573 frames span 3 minutes 39.1 seconds on a 30 fps timeline. The published Windows and Linux bundles ship with PyEmuera 3.0.0 and PyPy 8.0.1 (Python 3.12.15).

With PyEmuera 3.1.0, the full time-synchronized playback averaged **29.4 fps with PyPy 8.0.1** and **5.9 fps with CPython 3.12.10** in an 80×25 Windows 10 ConPTY terminal.

## Smartphones

To try the text version in a Python 3.10 or later terminal app, run `python PyEmuera.pyz "variant-folder"` where the app can read game files and write saves. We have not tested 3.5.0 on smartphones.

## Saving in Emuera formats

PyEmuera can write Emuera text and binary saves. Start the variant with either command and save from within the game.

```sh
python PyEmuera.pyz "variant-folder" --save-format emuera-text
python PyEmuera.pyz "variant-folder" --save-format emuera-binary
```

Emuera-format saves go in the variant's `.pyemuera/native-saves` directory. PyEmuera uses JSON saves by default and can load existing Emuera saves. Include the `.pyemuera` directory when backing up a variant.

Saving settings from the GUI writes `emuera.config` or `debug/debug.config` in the variant folder. Edited key macros are saved in `macro.txt`. Closing the debug window can write `debug/watchlist.csv` and `debug/console.log`. The GUI's optional `--record` file contains the game protocol exchange, including displayed content, input and host replies.

## Documentation

- [Command-line options](docs/cli.md) · [GUI controls](docs/gui-jsonl.md) · [Features](docs/features.md) · [Changelog](CHANGELOG.md)
- [JSONL v1](docs/jsonl-api.md) · [JSONL v2](docs/gui-protocol.md) · [Translation service](docs/translation-jsonl.md)
- [Compatibility notes in Japanese](COMPATIBILITY_ja.md) · [Architecture in Japanese](ARCHITECTURE_ja.md) · [Emuera Compatibility Survey](https://github.com/Meistertech-JP/Emuera-Compatibility-Survey/releases/tag/v1.3.0)
- [License](LICENSE) · [Third-party notices](THIRD_PARTY_NOTICES.md) · [Sources](SOURCES.md)

For the source and tests, download `PyEmuera-3.5.0-source.zip` from the release assets. GitHub’s automatic “Source code” archives have different contents. These recordings show earlier terminal examples.

![Terminal gameplay](docs/images/gameplay-demo.webp)
![Real-time wireframe rendering in ERB](docs/images/wireframe-demo.webp)

Run `python PyEmuera.pyz --help` to list options. From the source directory, `python run_pyemuera.py --help` also works. The [developer guide](README_DEVELOPERS_ja.md) covers tests and builds.

Report reproducible problems in [GitHub Issues](https://github.com/Meistertech-JP/PyEmuera/issues) with the PyEmuera version, OS, Python version, variant, and steps to reproduce.
