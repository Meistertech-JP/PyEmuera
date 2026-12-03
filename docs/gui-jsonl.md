# Run a variant in the reference GUI

[日本語](gui-jsonl_ja.md)

Extract the runtime ZIP, open its directory, and run the following command. The GUI needs Python 3.10 or later, Tcl/Tk and a graphical display. Run `python -m tkinter` to open a test window. Rendering and clicks were verified on Windows 10 with Python 3.12.10 and Tk 8.6.15.

```sh
python -m tools.reference_gui "variant-folder" --engine PyEmuera.pyz
```

In a source checkout, omit `--engine` to use the local Python sources. To play in a terminal, run `python PyEmuera.pyz "variant-folder"`. Terminal play and the reference client's `--stdio` and `--replay` modes work without Tk or a display.

## Translate displayed text

The client starts a separate translation process when you supply a profile. For example, load the model named in the LM Studio profile, start its local server, and run:

```sh
python -m tools.reference_gui "variant-folder" --engine PyEmuera.pyz --translation-profile examples/translation/local-plamo3.json
```

The profiles live in `examples/translation/`. Use `deepl-free.json` with the `DEEPL_AUTH_KEY` environment variable for DeepL Free, or `openai.json` with `OPENAI_API_KEY` for OpenAI. Selecting a remote service sends the text selected for translation to that service. Store the **name** of the environment variable in `api_key_env`.

For your own endpoint, copy a profile and set `base_url`, `model`, `source_lang` and `target_lang`. Select `openai_chat` for chat completions or `openai_completions` for PLaMo Translate raw completions. PLaMo 2 and 3 have separate profiles for their model-specific prompts. You can also run the translation service independently:

```sh
python PyEmuera.pyz --translation-jsonl --profile examples/translation/local-plamo3.json
```

Translations belong to the displayed source text. The game keeps its original button values, typed input, saves and ERB history.

## Connect a frontend

```sh
python PyEmuera.pyz "variant-folder" --jsonl-api --jsonl-version 2
```

Use one UTF-8 JSON object per line on standard input and output. Read the session, epoch and required host capabilities from `hello`, then send `client.attach`. Requests carry `protocol`, `id`, `session`, `epoch`, `method` and `params`. Existing clients can continue to select v1 with `--jsonl-api` alone.

The host measures its own fonts and viewport. Draw at the coordinates supplied by the runtime and include the displayed frame and layout revisions in pointer requests. Identify an image by its ID and revision. Retrieve its pixels in chunks using `asset.read`, present the complete frame and then send `frame.ack`. Font and DPI differences can change line breaks.

For message formats and working examples, see the [GUI protocol](gui-protocol.md) and the [translation protocol](translation-jsonl.md).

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

On Windows the runtime uses GDI+ to decode images. The portable path supports BMP and a subset of PNG, including non-interlaced 8-bit RGBA and indexed PNGs. The portable PNG reader does not decode 16-bit or Adam7 images.
