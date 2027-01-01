# Changelog

[日本語](CHANGELOG_ja.md)

## 3.6.0

- When the requested font is missing, PyEmuera looks for a fallback that matches the game's language. See [Fonts and platforms](docs/platforms_en.md) if Japanese punctuation appears centered.
- Choose **PyEmuera → Save format (next launch)** to select JSON, Emuera text or Emuera binary for each game. JSON remains the default. Selecting a format leaves existing saves untouched.
- Open **PyEmuera → Environment report** to check fonts and rendering. From a terminal, run `python PyEmuera.pyz --diagnose`.
- Font fallback now considers Japanese, Chinese and Korean text. Selecting a Japanese face on Linux corrects the placement of Japanese commas and full stops. Of the ten prior Linux environment differences, two involving Arial remain.
- We reduced repeated work in variable and array access and declared type resolution. Linux PyPy schedules image requests more promptly while a GUI frame with image updates awaits acknowledgment.
- JSONL v2 encodes ordinary display patches once, keeping the same size limits and fallback paths.
- The release suite covers 4,461 IDs, including 38 additions since 3.5.0. All applicable tests passed on Windows 10 and Alpine Linux under QEMU.
- Game and debug windows now recover from saved positions outside the available desktop.

## 3.5.0

- The standalone `PyEmuera.pyz` now includes the GUI and translation profile templates. An interactive launch without arguments opens the GUI and falls back to the CLI if Tk or a display is unavailable. Double-clicking the file in a game folder on Windows requires a .pyz association with a Python installation that has working Tk support.
- Use `--gui` or `--cli` to choose a mode. Passing just the game path still starts the CLI. On Windows, `Start_PyEmuera.bat` opens the GUI when run interactively without arguments. Dropping a game folder onto it starts the CLI. Redirected input or output, replay, static checks, the JSONL API and the standalone translation service do not automatically open the GUI.
- Help → Settings now groups 64 game settings into eight tabs. The debugger has a separate dialog with seven settings. Menus and the input field follow Emuera more closely. The GUI starts in Japanese on first use and can switch to English.
- Show or hide the [translation pane](docs/gui-jsonl.md), drag its divider to change the height, or detach and reattach it without losing the translation history. Choose the font, text size, text color and background color independently of the game.
- PyEmuera → Restart in CLI… checks the terminal and interpreter before restarting. The GUI explains when it detects an unsupported operation. A game may still require GUI features later. Restarting discards unsaved progress without an automatic save. Cancel is the default.
- The loader skips unnecessary tokenization when scanning for function calls. The runtime also does less repeated work when resolving local variables and evaluating expressions.
- GUI image updates can negotiate `asset.delta` for RGBA8 spans and solid-color images. Optional `asset.zlib` compresses image-read chunks. The runtime checks image generations and CRC32, falls back to a full read when a delta cannot be applied, and the Tk client retains fewer images during continuous updates. Image-fetch and decompression work varies with image content and environment.
- On Windows, incoming messages can wake the GUI, reducing the CPU time spent checking an empty queue. When two regions change far apart in an image, Tk can skip converting the rows between them. The transfer code now samples more parts of each large chunk before deciding whether to compress it.

## 3.2.0

- The new Tk reference GUI displays images, backgrounds, sprites and animations. It handles keyboard and mouse input, settings, diagnostics, restart and exit. The GUI runs in a separate process and communicates over JSONL v2. The CLI and JSONL v1 remain available.
- [Translation settings](docs/gui-jsonl.md) let you choose the endpoint, model, languages and authentication for DeepL Free or Pro, OpenAI, LM Studio (including PLaMo Translate) and other OpenAI-compatible APIs. A separate service translates displayed text. Game input, button values, original strings and saves stay intact.
- The GUI uses GDI+ on Windows and a portable image path on Linux and other systems. Support includes CMYK and YCCK JPEG color conversion and text in WMF and EMF files. See the [image format limits](docs/gui-jsonl.md).
- The GUI receives frame updates as patches, checks resource generations before reusing cached images and fetches image chunks in parallel. It acknowledges frames after drawing and discards incomplete transfers. Tk now retains fewer images during continuous updates.
- When `SWAP` operands have different types, the engine reports the error before calling functions in their subscripts. Parsing fixes cover disabled full-width spaces, continued lines and diagnostics for missing delimiters in formatted strings.
- Character and save commands now match Emuera more closely in error location and warning count. A read-only save slot stays visible after `DELDATA` fails.
- Waits preserve accepted text in the display history. Forced `TWAIT` still suspends execution for zero or negative durations. Fixes also cover key state, focus and mouse coordinates.

See [verification scope](docs/features.md) for Windows and Linux regression results and the interactions tested in the GUI.

## 3.1.0

- Improved expression, array and reference handling, control flow, input, and diagnostics using Emuera1824+v24 observations. Updated SAVE/LOAD behavior and regression coverage.
- Added off-screen bitmap and sprite handling for supported operations. Terminal output remains text.
- Added a JSON Lines interface for inspecting the live game and submitting input.
- Updated the runtime bundle to ZORKERB r30, including both games and their launchers.
- Reduced work during initialization, expression evaluation and loops. Performance and input responsiveness vary with the route.

See the [feature overview](docs/features.md), [compatibility details](COMPATIBILITY_ja.md) and [API reference](docs/jsonl-api.md).

## Earlier releases

See the [3.0.0 release and previous versions](https://github.com/Meistertech-JP/PyEmuera/releases).
