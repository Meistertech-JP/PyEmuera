# PyEmuera (Pamyura)

[日本語](README_ja.md) · [Download 3.2.0](https://github.com/Meistertech-JP/PyEmuera/releases/tag/v3.2.0) · [Changelog](CHANGELOG.md)

PyEmuera runs Emuera games (variants) in Python. It is an independent implementation that follows the behavior of Emuera 1.824+v24.

In 3.2.0 you can play in a window with graphics and clickable buttons. Turn on translation to read the original text and a translation together.

![The reference GUI displays a lake scene and the English translation below the Japanese dialogue.](docs/images/translation.png)

## Play your first game on Windows

1. Install [Python for Windows](https://www.python.org/downloads/windows/) 3.10 or later. You can check the version by opening Python from the Start menu.
2. Download `PyEmuera-3.2.0-runtime.zip` from the [release page](https://github.com/Meistertech-JP/PyEmuera/releases/tag/v3.2.0). Right-click the ZIP and select **Extract All**.
3. Open your game folder. Copy `PyEmuera.pyz` from the extracted files into the folder that contains `ERB` and `CSV`. **Double-click `PyEmuera.pyz`** to play in a text window. You can keep the original `Emuera.exe`.

```text
Game folder
├─ ERB/
├─ CSV/
├─ emuera.config    (if present)
├─ Emuera.exe       (if present)
└─ PyEmuera.pyz     ← copy here
```

If Windows asks which app to use, choose Python under **Open with**. If double-clicking fails or you prefer to keep the files separate, **drag the entire game folder onto `Start_PyEmuera.bat`** in the extracted runtime.

![Playing the bundled Walkbook sample in a Windows console](docs/images/game-cli.png)

## Play in a window with graphics and mouse controls

1. Place `PyEmuera.pyz`, the entire `tools` folder and the `examples` folder (translation profiles) from the same runtime ZIP in your game folder. If those folders already exist, use the alternative below.
2. In that folder, Shift-right-click an empty area and open PowerShell. You can also type `cmd` in the File Explorer address bar and press Enter.
3. Enter the following command. The dot means the game folder you just opened.

```console
python -m tools.reference_gui . --engine PyEmuera.pyz
```

The GUI needs Python with Tcl/Tk and a graphical display. Run `python -m tkinter` to check that a small window opens. Try a copy of the game first if you want to keep settings and macros untouched. Saving them in the GUI can update files shared with Emuera.

| Pamyura Walkbook, included in the runtime | Sprite rendering in a short ERB example |
| --- | --- |
| ![Buying a map and walking in the park](docs/images/game-gui.png) | ![A sunset over a lake in a scene written for these screenshots](docs/images/sprite-gui.png) |

### Run from the extracted runtime folder

To keep the game separate, run either command below from the extracted runtime folder. Replace `variant-folder` with the path to your game. The first command opens the text version and the second starts the GUI. On Linux, use `python3` if needed.

```sh
python PyEmuera.pyz "variant-folder"
python -m tools.reference_gui "variant-folder" --engine PyEmuera.pyz
```

## Translate on-screen text

Choose **PyEmuera → 表示言語 → English**, then **Translation → Translation settings…**. Select DeepL Free or Pro, OpenAI, LM Studio (including PLaMo Translate), or your own OpenAI-compatible API. Choose the languages and supply the endpoint, model and API key as needed. Check the connection and enable translation to translate eligible text automatically.

![Translation settings for PLaMo 3 Translate in LM Studio](docs/images/translation-settings.png)

Right-click text to translate a specific line. Use Shift + right-click while waiting to advance a message. During `INPUTMOUSEKEY`, the game receives the right-click. Translation leaves the original text, player input, button values and saves unchanged.

Ordinary play works offline. Translation sends eligible text, including any names displayed in it, to the selected endpoint. Remote services require internet access. Use an existing API key or enter one for this session. If you choose to save a key, Windows stores it in your user environment and Linux uses a private plain-text file in your settings directory. The GUI asks before replacing an existing value. Programs running as the same user can read saved keys. [Translation setup](docs/gui-jsonl.md)

## What's new in 3.2.0

- The independent reference GUI supports backgrounds, sprites, animation, mouse and keyboard input, settings, diagnostics, restart and exit. It serves as a reference for a future full GUI. Audio playback is unsupported.
- Windows uses GDI+ for graphics. Linux and other systems can use a portable implementation. JPEG and metafile support depends on the encoding and drawing commands. Glyphs and text widths depend on the installed fonts.
- Fixes bring input history during waits, save handling, expression evaluation order and syntax diagnostics closer to the behavior observed in Emuera.
- Terminal play and JSONL v1 remain available. JSONL v2 lets external clients display frames and images and handle input. Translation runs in a separate process.

We ran the formal CPython suite on Windows 10 and Linux. During development we also tested image display, dialogue and the return from battle in selected games with CPython and PyPy on both systems. See [features and tested scope](docs/features.md).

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

To try the text version in a Python 3.10 or later terminal app, run `python PyEmuera.pyz "variant-folder"` where the app can read game files and write saves. We have not tested 3.2.0 on smartphones.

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
- [Compatibility notes in Japanese](COMPATIBILITY_ja.md) · [Architecture in Japanese](ARCHITECTURE_ja.md) · [Emuera Compatibility Survey](https://github.com/Meistertech-JP/Emuera-Compatibility-Survey)
- [License](LICENSE) · [Third-party notices](THIRD_PARTY_NOTICES.md) · [Sources](SOURCES.md)

The source code and tests are in `PyEmuera-3.2.0-source.zip`. These recordings show earlier terminal examples.

![Terminal gameplay](docs/images/gameplay-demo.webp)
![Real-time wireframe rendering in ERB](docs/images/wireframe-demo.webp)

Run `python PyEmuera.pyz --help` to list options. From the source directory, `python run_pyemuera.py --help` also works. The [developer guide](README_DEVELOPERS_ja.md) covers tests and builds.

Report reproducible problems in [GitHub Issues](https://github.com/Meistertech-JP/PyEmuera/issues) with the PyEmuera version, OS, Python version, variant, and steps to reproduce.
