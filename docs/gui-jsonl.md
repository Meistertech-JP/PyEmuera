# Play a variant in the PyEmuera 3.6.0 GUI

[日本語](gui-jsonl_ja.md)

**Place the 3.6.0 `PyEmuera.pyz` alongside the variant's `ERB` and `CSV` directories.** On Windows, double-click the file if `.pyz` files are associated with a compatible Python. You can leave `Emuera.exe` in place. The archive includes the GUI, Japanese and English interface strings and translation presets. You do not need to copy `tools/` or `examples/`.

In an interactive terminal, run the first command from the variant directory. Use the second command to open a game elsewhere.

```sh
python PyEmuera.pyz
python PyEmuera.pyz --gui "variant-folder"
```

Without a game path, the GUI looks for `ERB` beside the archive first, then in the working directory. If neither has it, choose a folder or cancel to exit without starting a game.

### If the GUI does not open

- You need Python 3.10 or later, Tkinter, Tcl/Tk and a graphical display. Run `python -m tkinter` with the same Python you use for the game and check for a test window. On Windows, enable Tcl/Tk in the Python installation. On Linux, install Tkinter and Tcl/Tk for your interpreter. For PyPy, check with `pypy3 -m tkinter`. The 3.2.0 baseline measurement on Linux PyPy used system Tcl/Tk 8.6.17 because the bundled Tcl failed to load.
- With no arguments, the launcher uses the CLI if Tk cannot start or if stdin or stdout is redirected. Use `--gui` to see a startup error. It requires unredirected input and output and cannot be combined with automation options.
- `python PyEmuera.pyz "variant-folder"` still starts the CLI. To select the terminal explicitly from the variant directory, use `python PyEmuera.pyz --cli`.

For PyPy on Linux, choose a build for your distribution and its matching Tkinter support. A Tkinter package for CPython alone may leave PyPy without Tk support.

On Alpine Linux 3.24.4 we verified dialogue, battle and return from an animation with a test copy of PyPy 8.1.1 using system Tcl/Tk 8.6.17 and zlib 1.4. Switching only Tcl/Tk in that environment left a child process crash during PNG decompression. This test does not establish support with the original bundled libraries. Check the loaded zlib version with `pypy3 -c "import zlib; print(zlib.ZLIB_RUNTIME_VERSION)"`.

![Game with a choice of actions](screenshots/play.png)

## Menus and game settings

The interface starts in Japanese. Choose **PyEmuera → 表示言語 → English** to switch to English. The interface language is independent of the game's original text, Emuera's `useLanguage` setting and the source and target languages for translation. If the variant disables **Show the menu** (`UseMenu`), the menu bar stays hidden.

| Control | How to use it |
| --- | --- |
| File | Restart, save or copy the original log, return to the title screen, reload all code, a folder or selected files, or exit. To copy a log, select text in the preview and choose **Copy**. Some actions depend on the game state. |
| Input field | Right-click for editing and macros. With macros enabled, switch groups with Ctrl+0 through Ctrl+9. Use Shift+F1 through Shift+F12 to store the current text and F1 through F12 to recall it. Changes are saved to `macro.txt`. Enter `red\nblue` to submit two successive answers. Esc stops the remaining entries. At a value prompt, Esc submits nonempty text with message skipping. |
| Help → Settings | Edit 64 settings on eight tabs named Environment, Display, Window, Font, System, System 2, Compatibility and Analysis. The six file-only settings stay outside the dialog. |
| Debug | Start with `python PyEmuera.pyz --gui --debug "variant-folder"` to show this menu. Press Ctrl+D to open the debug window and Ctrl+R to refresh it. Open **Configuration → Configure…** in that window to edit the seven debug settings. |

The runtime reads `CSV/_default.config` (or `CSV/default.config`), then `emuera.config` in the game root, then `CSV/_fixed.config` (or `CSV/fixed.config`). Fixed settings are locked. Choosing a preset only changes the draft.

**Save** writes to `emuera.config` for the next launch. **Save and restart** restarts the game after saving. Debug settings go to `debug/debug.config` and take effect the next time the configuration is loaded. **Cancel** or the dialog's close button discards the edits. Emuera reads these shared files on its next launch from the same folder.

Scroll up to see default text in the log color. Text with an explicit HTML color keeps that color. Scrolling back to the bottom restores the normal palette.

In a sequence, `(1\n)*3` repeats the text including the separator. A trailing separator adds an empty answer. To prevent excessive expansion, the GUI limits input and intermediate strings to 1,048,576 characters and nesting to 64 levels.

### Multiple instances and save locations

When multiple instances are disabled, the new game will not start if the same user already has a GUI with the same launch name open. On Windows and Linux, the GUI uses the pyz name as the equivalent of the original executable name. Two copies named `PyEmuera.pyz` count even in different game folders. CLI, API and translation processes do not count. On Linux, the instances must share the same local `/tmp` directory.

`UseSaveFolder` affects where original saves are read and how text files are handled. `SystemSaveInBinary` affects `SAVEDATA` declaration checks. Regular GUI saves still use JSON under `.pyemuera/saves/`. To write a native format, use `--save-format` on the CLI.

The editor line argument preserves whitespace as in Emuera. It remains editable even when provided by `_fixed.config`. The value from that file takes precedence again on reload.

### Restart in a terminal

Save your progress in the game, then select **PyEmuera → Restart in CLI…** at a regular input prompt. **Unsaved progress will be lost.** The switch does not autosave or transfer the running game state. Cancel is the default.

During an `INPUTMOUSEKEY` wait or after detecting an operation the CLI cannot perform, such as reading pointer coordinates, the menu disables the switch and gives the reason. An enabled menu item does not guarantee that you can finish the game in the CLI.

After confirmation, the GUI checks the Python installation, terminal, game and current input prompt. It starts the CLI only after the old runtime exits cleanly. Windows opens a new console. Linux requires a foreground terminal. To return to the GUI, wait for the CLI to exit and launch the game with `--gui`.

<details>
<summary>Settings examples</summary>

![Eight game settings tabs](screenshots/settings.png)

![Debug settings](screenshots/debug.png)

</details>

## Translate displayed text

Open **Translation → Translation settings…** and select the engine and source and target languages. Ordinary play works offline. **Test connection / list models** contacts the selected endpoint. **Enable translation** starts sending eligible screen text, including text queued automatically at input prompts. This can include a player's name if the game displays it.

| Translation engine | Initial setup |
| --- | --- |
| DeepL Free / Pro | Choose the endpoint for your plan and supply your DeepL key. |
| OpenAI | Select an accessible model and supply your API key. |
| LM Studio (PLaMo Translate) | Prepare a PLaMo Translate model in LM Studio, then follow the steps below. |
| LM Studio (other LLMs) | Choose your local server URL and model. For chat models you can customize the translation prompt. |
| Other OpenAI-compatible API | Enter the provider's URL, request format and model ID. If authentication is required, use a key for this endpoint. |

### Use PLaMo Translate with LM Studio

1. Prepare the model in LM Studio and select **LM Studio (PLaMo Translate)** in the translation dialog.
2. Enter the server URL and choose **PLaMo 2 Translate** or **PLaMo 3 Translate** to match the model. The preset supplies the raw prompt format and stop sequence.
3. Select the source and target languages and click **Test connection / list models**. Choose a listed model or enter the ID advertised by the server. If the server is offline, start it in LM Studio or select the option to start it with `lms` when testing the connection.
4. Choose **Enable translation**. Use **Save settings** to keep this setup for next time. **Import JSON…** opens an existing profile and **Export JSON…** writes a portable copy.

### Arrange the translation pane

- Choose **Translation → Show translation pane** and drag the divider up or down to adjust the height. Translation continues when you choose **Hide translation pane**. Choose **Stop translation** to stop new requests.
- **Detach translation pane** opens a separate window that you can resize or move to another monitor. Choose **Reattach translation pane** or close the detached window to put it back. Detaching and reattaching preserve the transcript, text being entered and the pending game input. If the window is out of sight, choose **Restore translation window position**.
- Open **Translation appearance…**, select a font, text size (6–48), text color and background color, then choose **Apply**. The game's own text settings stay unchanged.

### Credentials and preferences

Under **API key**, select **Use existing key** or **Use temporarily**. The second option opens the masked field for a session key. To save a key, select **Store key when saving settings** and then **Save settings**. Windows stores the key in the current user's environment. Linux stores it as plain text in the `translation-keys/` subdirectory of the PyEmuera settings directory, with access restricted to the owner. Other programs running as the same user can read saved keys. The GUI asks before saving a key for the first time or replacing an existing value. Saved settings and exported profiles omit the secret value.

Preferences live in `%APPDATA%/PyEmuera` on Windows and `$XDG_CONFIG_HOME/PyEmuera` (default `~/.config/PyEmuera`) elsewhere. `gui.json` holds the interface language, pane layout and appearance. `translation.json` holds the translation engine and profile. Set `PYEMUERA_CONFIG_HOME` to choose a different directory. On Windows, saved keys still use the current user's environment.

### Translate manually

**To translate a sentence manually, enable translation and right-click its text or button label on the game canvas.** For example, clicking the number in a score label can select the sentence that contains it. A click on empty space sends no translation request. During a `WAIT`-style prompt, right-click advances the game and skips subsequent message waits up to a value input or `FORCEWAIT`. Use Shift+right-click to translate text at these prompts. An `INPUTMOUSEKEY` wait sends the right button to the game. The translation pane shows the result while the original game buttons retain their values. The client discards stale translations after a page or profile change.

<details>
<summary>Translation examples with sample translations</summary>

![Configure a service](screenshots/translation-setup.png)

![Docked translation panel](screenshots/translation-docked.png)

![Separate translation window](screenshots/translation-detached.png)

</details>

## Connect a frontend

The GUI uses the same Python interpreter and pyz to run the game runtime and, when needed, the translation service as separate child processes. It handles display and input without direct access to the VM or saves. The following command starts the JSONL v2 game service alone.

```sh
python PyEmuera.pyz "variant-folder" --jsonl-api --jsonl-version 2
```

Use one UTF-8 JSON object per line on standard input and output. Read the session, epoch and required host capabilities from `hello`, then send `client.attach`. Requests carry `protocol`, `id`, `session`, `epoch`, `method` and `params`. Existing clients can continue to select v1 with `--jsonl-api` alone.

The host measures its own fonts and viewport. Draw at the coordinates supplied by the runtime and include the displayed frame and layout revisions in pointer requests. Identify an image by its ID and revision. Retrieve its pixels in chunks using `asset.read`, present the complete frame and then send `frame.ack`. Font and DPI differences can change line breaks.

Run `python PyEmuera.pyz --translation-jsonl` for the translation service alone. From an extracted runtime ZIP, you can specify an external profile with `python PyEmuera.pyz --translation-jsonl --profile examples/translation/local-plamo3.json`. For message formats and examples, see the [GUI protocol](gui-protocol.md) and [translation protocol](translation-jsonl.md).

For example, changing the window width to 800 and the height to 600 and choosing **Save** in the settings dialog sends `config.set` to the game child with `{"WindowX":800,"WindowY":600}` in `params.values`. An ordinary save takes effect on the next game startup. **Save and restart** advances to a new epoch after saving. The frontend owns unsaved dialog edits, file selection, the clipboard and translation profile/key selection. The game runtime writes the configuration file and owns ERB input waits, history and saves. A manual translation `submit` goes to the translation child.

The **PyEmuera → Developer tools → Runtime (JSONL API)** menu includes `get_state`. Choose **Help → Settings** for Emuera-compatible settings.

## Record and replay

Use the developer module from an extracted runtime ZIP or a source checkout. In a checkout, omit `--engine` to use the local `run_pyemuera.py`. The options `--record`, `--replay`, `--stdio` and `--translation-profile PATH` belong to this module. The `--stdio` and `--replay` modes work without Tk or a display.

```sh
python -m tools.reference_gui "variant-folder" --engine PyEmuera.pyz --record session.jsonl
python -m tools.reference_gui "variant-folder" --engine PyEmuera.pyz --replay session.jsonl
```

Recordings include screen content, inputs and host replies. Use the same variant, starting saves and runtime to replay a session. Wall-clock time and randomness can affect comparisons when the game depends on them.

## Image updates in 3.5.0

A client can advertise `asset.delta` to receive viewport image deltas and `asset.zlib` to enable compressed read chunks. Solid-color images have a compact representation; clients validate generations and CRC32 after applying a delta and can fall back to a complete image. The Tk client retains fewer images during continuous updates. Fetch and rendering costs vary with image content, update size, Python, OS and Tk/GDI+. See the [JSONL v2 wire protocol](gui-protocol.md) for negotiation and limits.

## Differences between hosts

Three host differences matter when comparing a recording across machines.

| ID | What can change | How to check |
| --- | --- | --- |
| H01 · Fonts and DPI | A missing font or different scaling changes glyph widths, line breaks and hit regions. | Compare the viewport dimensions, DPI and `font.measure` replies for the same string. |
| H02 · Host windows | Tk and WinForms use different window decorations, dialogs and default tooltip styling. | Compare the selected value, focus and applied setting. Use a screenshot when the appearance matters. |
| H03 · Clocks | Timer granularity and the time it takes to display a frame can change wall-clock intervals. | Compare the first presentation acknowledgement, input ID and expiry event. |

On Windows the runtime decodes images with GDI+. Linux and other non-Windows systems use the portable standard-library path, which decodes PNG including 16-bit and Adam7 images, BMP including RLE4 and RLE8, the first frame of GIF images, 8-bit Huffman JPEG, and selected TIFF, ICO, WMF and EMF files. Supported TIFF inputs include some strip-based grayscale and RGB images and bilevel images with CCITT Modified Huffman, Group 3 (including mixed one- and two-dimensional rows) or Group 4 compression. The portable metafile path draws solid rectangles, ellipses, lines and polylines with supported pens, single and compound polygons with alternate or winding fill, and selected text records. It uses available system fonts for text. Font selection and rasterization can affect glyph shapes, advances and individual pixels. The renderer can use the system FreeType library for CFF outlines when available.

For uncompressed 8-bit RGB TIFF strips, the portable decoder follows Emuera's partial-read behavior. It reads a single strip using the image dimensions and displays a short strip as opaque black. A strip offset outside the available image data causes a load failure.

Portable EMF playback applies `EMR_SETARCDIRECTION` to ellipses, elliptical arcs (`EMR_ARC`), chords (`EMR_CHORD`) and pie wedges (`EMR_PIE`). The default direction is counterclockwise. Chords and pie wedges use the selected brush to fill the closed shape, then stroke its flattened edges. When only the stroke is drawn, supported geometric pens use the original curve's end tangents. Ellipse outlines use tangents for supported dashed and dotted geometric pens when there is no fill.

Placeable WMF uses the header's logical units to determine image dimensions. Rectangles, rectangular clips, lines, polylines, and polygons support positive window scaling. Solid vector strokes use round or elliptical pen outlines at fractional and unequal horizontal and vertical scales. With a wide border, a one-pixel-wide or one-pixel-high rectangle draws a flat-ended stroke along its remaining axis. A 1 × 1 rectangle stamps the pen once, scaled independently along each axis. Some wide pen sizes have limited support. WMF text supports unit and half scale in frames with 96 logical units per inch.

For standard WMF without a placeable header, the portable decoder derives a physical frame from supported drawing records and clips. It uses the fixed Windows comparison display (2560 × 1440 pixels, 609 × 348 mm) as the reference device. Supported vector records can use pixel mapping, fixed isotropic mapping (`MM_ISOTROPIC`), or fixed anisotropic mapping (`MM_ANISOTROPIC`), including reflected axes. The five fixed physical modes (metric, inch and twip units) use the same reference device. This path also plays supported text records with horizontal or rotated placement, background and rectangular clipping. The available fonts affect glyphs, advances and pixel output. The horizontal TrueType text path uses vertical device metrics from the installed font where applicable. Upright horizontal runs use the snapped half advance for center alignment, including signed advances. Mapping mode, window origin and window extent can change between drawing operations. The current clip remains in device coordinates.

The portable renderer supports dashed, dotted, dash-dot, and dash-dot-dot cosmetic pens in WMF and EMF. These patterns advance in device pixels, including clipped segments. Placeable WMF renders a styled pen as a solid stroke when its mapped horizontal width rounds to more than one pixel. EMF geometric pens also support these patterns within the supported stroke width and transform ranges. The pen width scales the pattern in world coordinates, and the renderer applies the round or elliptical caps of the realized pen.

EMF wide text records can address glyphs by number in the selected font. Glyph numbers are specific to each font, so a substitute font can display different glyphs. Numbers outside the selected font's range use its missing-glyph outline.

The portable decoder uses the bundled independent calibration to convert CMYK and YCCK JPEG display colors. Verification through 3.2.0 compared ERB pixel readbacks with Emuera for the retained CMYK fixture and three independent images. Some TIFF and ICO variants and advanced metafile operations, including arbitrary world transforms, remain unsupported.

## Save format per game

**PyEmuera → Save format (next launch)** takes effect the next time you start that game. JSON uses `.pyemuera/saves`. Both Emuera formats use `.pyemuera/native-saves` and overwrite the same slot there. Reads check the selected directory first, the other directory next and the original saves last. Deleted slots stay hidden.

Changing formats does not convert or export saves. To test a save in Emuera, use a separate copy of the same game and an empty slot. User-defined `SAVEDATA CHARADATA` requires binary saves. Embedded line breaks in `SAVESTR` can shift elements when reloading text saves. Check the restored data before relying on a transfer.

Open **PyEmuera → Environment report** to inspect selected fonts. On Linux, the available fonts depend on your installation. For details on font selection, see `docs/platforms_en.md` in the source archive.
