# Run a variant in the reference GUI

[日本語](gui-jsonl_ja.md)

Extract the runtime ZIP, open its directory, and run the following command. The GUI needs Python 3.10 or later, Tcl/Tk and a graphical display. Run `python -m tkinter` to open a test window.

```sh
python -m tools.reference_gui "variant-folder" --engine PyEmuera.pyz
```

On both Windows 10 and Linux, we ran the Tk client under CPython and PyPy and checked JPEG display, dialogue, combat, spell effects and the return to battle. The recorded pixel and game state checks used development build `0d22fcfc…`. We also tested translation settings and the translated text pane with local test services on both systems. The exact interactions tested varied by OS.

In a source checkout, omit `--engine` to use the local Python sources. To play in a terminal, run `python PyEmuera.pyz "variant-folder"`. Terminal play and the reference client's `--stdio` and `--replay` modes work without Tk or a display.

## Translate displayed text

On first launch, choose **PyEmuera → 表示言語 → English**. Open **Translation → Translation settings…** and choose the engine and the source and target languages. Ordinary play works offline. Once translation is enabled, eligible visible text is sent to the selected service, including text queued automatically during input waits. A name entered by the player may be part of that text.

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

### Credentials and preferences

Under **API key**, select **Use existing key** or **Use temporarily**. The second option opens the masked field for a session key. To save a key, select **Store key when saving settings** and then **Save settings**. Windows stores the key in the current user's environment. Linux stores it as plain text in the `translation-keys/` subdirectory of the PyEmuera settings directory, with access restricted to the owner. Other programs running as the same user can read saved keys. The GUI asks before replacing an existing value. Saved settings and exported profiles omit the secret value.

The display language applies to menus and controls. The variant controls its own language. The translation dialog sets the languages used by the translation service. On Windows the GUI saves its language in `%APPDATA%/PyEmuera/gui.json` and the translation setup in `translation.json` alongside it. Other systems use `$XDG_CONFIG_HOME/PyEmuera`, defaulting to `~/.config/PyEmuera`. Set `PYEMUERA_CONFIG_HOME` to override that directory. The variant keeps its Emuera-compatible settings in `emuera.config`, macros in `macro.txt`, and debug settings under `debug/`.

Translation runs in a separate process. To start the translation service on its own with an existing profile:

```sh
python PyEmuera.pyz --translation-jsonl --profile examples/translation/local-plamo3.json
```

**To translate a sentence manually, enable translation and right-click its text or button label on the game canvas.** For example, clicking the number in a score label can select the sentence that contains it. A click on empty space sends no translation request. During a `WAIT`-style prompt, right-click advances the game and skips subsequent message waits up to a value input or `FORCEWAIT`. Use Shift+right-click to translate text at these prompts. An `INPUTMOUSEKEY` wait sends the right button to the game. The translation pane shows the result while the original game buttons retain their values. The client discards stale translations after a page or profile change. Use **Stop translation** to stop sending new requests.

## Connect a frontend

```sh
python PyEmuera.pyz "variant-folder" --jsonl-api --jsonl-version 2
```

Use one UTF-8 JSON object per line on standard input and output. Read the session, epoch and required host capabilities from `hello`, then send `client.attach`. Requests carry `protocol`, `id`, `session`, `epoch`, `method` and `params`. Existing clients can continue to select v1 with `--jsonl-api` alone.

The host measures its own fonts and viewport. Draw at the coordinates supplied by the runtime and include the displayed frame and layout revisions in pointer requests. Identify an image by its ID and revision. Retrieve its pixels in chunks using `asset.read`, present the complete frame and then send `frame.ack`. Font and DPI differences can change line breaks.

For message formats and working examples, see the [GUI protocol](gui-protocol.md) and the [translation protocol](translation-jsonl.md).

For example, editing the window dimensions and choosing **保存** (Save) in the reference settings dialog sends `config.set` to the game child with `{"WindowX":800,"WindowY":600}` in `params.values`. An ordinary save takes effect on the next game startup. **保存して再起動** (Save and reboot) advances to a new epoch after saving. The frontend owns unsaved dialog edits, file selection, the clipboard and translation profile/key selection. The game runtime writes the configuration file and owns ERB input waits, history and saves. A manual translation `submit` goes to the translation child.

The **PyEmuera → Developer tools → Runtime (JSONL API)** menu includes `get_state`. Choose **Help → Settings** for Emuera-compatible settings.

## Record and replay

```sh
python -m tools.reference_gui "variant-folder" --engine PyEmuera.pyz --record session.jsonl
python -m tools.reference_gui "variant-folder" --engine PyEmuera.pyz --replay session.jsonl
```

Recordings include screen content, inputs and host replies. Use the same variant, starting saves and runtime to replay a session. Wall-clock time and randomness can affect comparisons when the game depends on them.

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

The portable decoder uses the bundled independent calibration to convert CMYK and YCCK JPEG display colors. Verification compared ERB pixel readbacks with Emuera for the retained CMYK fixture and three independent images. Some TIFF and ICO variants and advanced metafile operations, including arbitrary world transforms, remain unsupported.
