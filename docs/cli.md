# PyEmuera 3.6.0 command-line reference

[日本語](cli_ja.md)

## Starting a variant

Use Python 3.10 or later. Run the examples from the directory containing `PyEmuera.pyz`, or specify its path. Quote paths containing spaces. Substitute `python3` or a compatible `pypy3` as appropriate.

Place the 3.6.0 `PyEmuera.pyz` alongside the variant's `ERB` and `CSV` directories. Running it without arguments in an interactive terminal opens the bundled GUI. On Windows you can also double-click it if `.pyz` files are associated with a compatible Python. The GUI needs Tkinter, Tcl/Tk and a graphical display.

```sh
python PyEmuera.pyz
python PyEmuera.pyz --gui "variant-folder"
python PyEmuera.pyz --gui --debug "variant-folder"
```

**Passing just the game path still starts the CLI.** Use `--cli` to play in a terminal without specifying a path.

```sh
python PyEmuera.pyz --cli
python PyEmuera.pyz --cli "variant-folder"
python PyEmuera.pyz "variant-folder"
python PyEmuera.pyz "variant-folder/ERB"
python PyEmuera.pyz "variant-folder/ERB/Main.ERB" --check
python PyEmuera.pyz -h
```

On Windows, dragging the variant folder onto `Start_PyEmuera.bat` in the runtime ZIP passes a positional path and starts the CLI. In a source checkout, `python -m pyemuera` and `python run_pyemuera.py` default to the CLI even without arguments. Use `python run_pyemuera.py --gui "variant-folder"` for the GUI. A regular package installation includes the runtime and the `pyemuera` command. Use the standalone pyz or a source checkout for the GUI.

The optional positional argument `game` accepts one path. Give the folder containing `ERB` and `CSV`, the `ERB` folder itself, or a single `.ERB` file. An `ERB` folder selects its parent as the game root. A single file selects that file as the script target and uses its parent as the root, or the parent of `ERB` if the file is directly inside `ERB`. The root must contain `CSV`. Use `--` to end option parsing before a path beginning with `--`.

When you omit `game`, the launcher looks for an `ERB` subdirectory in this order.

| Mode | First | Second | If neither contains `ERB` |
| --- | --- | --- | --- |
| Standalone GUI | Archive directory | Working directory | Choose a folder or cancel to exit without starting a game |
| CLI | Working directory | Archive or launcher directory | `E_NO_ERB` |

Without arguments, redirected stdin or stdout and unrecognized terminal conditions select the CLI. Missing streams under Windows `pythonw` or `pypyw` still allow GUI startup. If the default launch cannot load Tk or create the initial window, it falls back to the CLI and uses the CLI search order. It never automatically reruns a game after it has started.

For the bundled sample in the runtime ZIP, try `python PyEmuera.pyz sample --inputs sample/replay.txt --no-wait`. In the source tree, replace both occurrences of `sample` with `examples/smoke`.

## Help and execution mode

| Option | Behavior |
| --- | --- |
| `--gui` | Open the GUI explicitly. You may add a game path and `--debug`. Redirected stdin or stdout and automation options such as `--inputs` cause exit status 2. If Tk cannot start, the launcher suggests a CLI command and exits with status 1. |
| `--cli` | Run in a terminal. No Tk required. |
| `-h`, `--help` | Print usage and the option list, then exit. |
| `--version` | Print the engine version and exit. |
| `--diagnose` | Print an environment report as JSON to stdout and exit. Available in the standalone `.pyz` and a source checkout; a pip-only installation does not include the report collector. Values requiring a live GUI host can remain unknown. The bitmap route is a selected path, not a bitmap drawing test. The report does not send data externally. |
| `--describe NAME` | Look up a bundled command, function, syntax item, or variable by name (case-insensitive) and print JSON without loading a variant. Try `--describe PRINTL`. Exit status is 0 for a match and 2 when the name is missing from the registry. |
| `--check` | Load and inventory scripts and data, and check declarations and initialization without running game flow. Exit status is 0 for a clean check, 2 for reported issues, or 1 on a fatal error. Use `--report` to save the compatibility results. |
| `--entry NAME` | Call the named ERB function first. Give the function name as in `--entry MAIN` for `@MAIN`. If the function returns, the run ends. `BEGIN` and `LOADDATA` can hand control to system flow. By default the engine starts its normal game flow, or uses the entry stored in a JSON replay. |
| `--debug` | Enable `[IF_DEBUG]` blocks. Off by default. A JSON replay recorded with debug enabled also enables them. |
| `--traceback` | Add Python traceback information or engine developer frames to terminal error output. Off by default. |

`--gui`, `--cli`, `--jsonl-api` and `--translation-jsonl` are mutually exclusive. Help and version exit during parsing. After parsing, `--describe` takes precedence over services and game startup. Use `--jsonl-version` only with `--jsonl-api` and `--profile` only with `--translation-jsonl`. Static checks, analysis, input replay, recording and reports continue to work from the terminal without `--gui`. Passing `--debug` alone also keeps the CLI.

## Input, replay, and VM limits

| Option | Behavior |
| --- | --- |
| `--inputs FILE` | Read replay input from a file. A `.json` suffix selects the structured `PyEmueraInput1` format. Other suffixes select one input per line. Both use UTF-8 with an optional BOM. The file limit is 64 MiB and a JSON replay may contain up to 1,000,000 input records. Ordinary play reads from the terminal or standard input by default. |
| `--wait` | Let `WAIT` consume input. This is the default for a new session. |
| `--no-wait` | Make `WAIT` return without consuming input. Mutually exclusive with `--wait`. If both flags are omitted, a JSON replay supplies the recorded setting. |
| `--seed N` | Set the initial Emuera SFMT seed using the low 32 bits of the integer. If omitted, use the seed from a JSON replay when present. Otherwise the engine seeds automatically. Recording input without a seed generates and stores a random 64-bit seed. Loading an old Python-RNG JSON save can resume its stored RNG stream. |
| `--allow-replay-mismatch` | Continue with a warning when replay validation finds a source, engine, or checked setting mismatch. Off by default. |
| `--max-steps N` | Set the cumulative VM instruction budget. `0` (default) means unlimited. Positive integers set a limit. Negative values are invalid. |
| `--max-frames N` | Set the ERB call-stack budget, from 1 to 100,000 frames. Default 4,096. |
| `--expression-backend {legacy,closures}` | Select the expression evaluator. The default is `legacy`, with the experimental `closures` evaluator available as an opt-in. If the flag is omitted, the `PYEMUERA_EXPRESSION_BACKEND` environment variable can set the default. |

## Terminal display and source encoding

| Option | Behavior |
| --- | --- |
| `--color {auto,always,never}` | Control ANSI text color and style. `auto` (default) enables styling when output is a terminal. `always` requests styling even when redirected. `never` disables styling. |
| `--renderer {auto,diff,stream}` | `auto` (default) switches to retained-frame rendering when repaint is needed. `diff` requests retained-frame rendering from the start. `stream` starts with append-only output and retains the main-screen viewport after a global background repaint. Retained rendering depends on terminal support. |
| `--columns N` | Set the logical text width used for rule strings, from 1 to 10,000. Default 100. |
| `--layout {terminal,raw}` | `terminal` (default) projects CP932 logical cells onto the terminal. `raw` emits original characters without that projection. |
| `--ambiguous-width {1,2}` | Tell the terminal layout how many cells your terminal uses for Unicode East Asian Ambiguous characters. Default 1. Choose 2 when your terminal displays them as double-width. |
| `--unbuffered-output` | Disable engine-side coalescing of terminal writes for diagnostics. Coalescing is enabled by default. |
| `--encoding ENCODING` | Choose how ERB, ERH, CSV, and configuration files are decoded. `auto` (default) follows the BOM when present and uses CP932 otherwise. An explicit Python codec such as `cp932` or `utf-8` overrides detection and decodes strictly. Replay inputs use their own UTF-8 rule. |

## Saves and native random state

| Option | Behavior |
| --- | --- |
| `--save-format {json,emuera-text,emuera-binary}` | Select the write format under the game root's `.pyemuera` directory. Native text and binary saves go in `.pyemuera/native-saves`. Existing native `.sav` files are detected automatically when loading. If omitted, use the replay's saved setting or `json` for a new session. |
| `--native-rng {source,restore}` | `source` synchronizes native RANDDATA through ERB's `INITRAND` and `DUMPRAND`. `restore` automatically saves and restores native random state with native saves. If omitted, use the replay's saved setting or `source` for a new session. |
| `--allow-rng-reseed` | Allow fresh SFMT state when exporting a legacy Python-RNG JSON save to native format. Requires explicit opt-in. |

## Diagnostic JSON files

These outputs are opt-in. Relative paths are based on the current working directory, as are relative `game` and `--inputs` paths. Report files must end in `.json` (case-insensitive). In regular CLI mode, keep them outside the game root's `ERB`, `CSV`, and `.pyemuera` trees and give each output a distinct path, different from the replay input. The engine creates missing parent directories when writing an output. For example, `python PyEmuera.pyz "variant-folder" --check --report "reports/check.json"` writes to `reports` under the working directory.

| Option | Behavior |
| --- | --- |
| `--report FILE.json` | Write the static compatibility inventory and diagnostics. Works in regular play and with `--check`. Analysis mode writes its own analysis report here. |
| `--error-report FILE.json` | Write structured error details if the run fails and the destination can be used. |
| `--session-report FILE.json` | Capture source hashes, reached functions, bounded instruction history, and the session outcome. |
| `--record-inputs FILE.json` | Record the actual input text and replay metadata in `PyEmueraInput1` format. Review the contents before sharing. |
| `--profile-vm FILE.json` | Collect VM timing and backward-branch counts during play. Instrumentation affects execution speed. |
| `--trace-report FILE.json` | Trace watched variable values and function entries during play. The output can include character names and values. Review it before sharing. |
| `--trace-vars NAMES` | Set a comma-separated variable watch list. Requires `--trace-report`. Default watch list: `TARGET,MASTER,ASSI,PLAYER`. |
| `--trace-functions NAMES` | Set comma-separated function-entry watchpoints. Requires `--trace-report`. The default function list is empty. |
| `--overwrite-reports` | Allow replacement of existing diagnostic JSON destinations. By default existing destinations are rejected. Analysis log replacement follows its own rule below. |

## Analysis mode

```sh
python PyEmuera.pyz --analysis "variant-folder/ERB"
python PyEmuera.pyz --analysis "First.ERB" "Second.ERB" --analysis-root "variant-folder" --analysis-log "reports/analysis.log" --report "reports/analysis.json"
```

| Option | Behavior |
| --- | --- |
| `--analysis ERB_OR_FOLDER [ERB_OR_FOLDER ...]` | Analyze one or more ERB files or directories in argument order and print a native-style transcript without running game flow. Directories supply their ERB files. Recursion and file sorting follow the variant configuration. |
| `--analysis-root GAME` | Set the directory supplying configuration and `CSV`. By default inference starts at the first target directory (or the first file's parent) and walks up to an `ERB` folder's parent or an ancestor containing `CSV`. |
| `--analysis-log FILE.log` | Set the transcript destination. Default is `Analysis.log` in the analysis root. An explicit relative path is based on the working directory and must end in `.log` (case-insensitive). The log uses UTF-16LE with BOM and CRLF. An existing log at that path is replaced, independently of `--overwrite-reports`. |

Both path modifiers require `--analysis`. Omit the positional `game` argument, `--check`, `--entry`, `--inputs`, `--session-report`, `--record-inputs`, `--profile-vm`, and `--trace-report` in this mode. Analysis uses `--encoding` and `--debug` and can write `--report` and `--error-report` JSON files. The analysis error writer has no game-root exclusion check. Choose separate JSON paths outside game data. Analysis writes the log before attempting the success report.

## JSON Lines API

`--jsonl-api` starts the external runtime API over standard input and output, one JSON object per line. It is off by default. Supply `game` as usual and use a protocol client for input. Omitting `--jsonl-version` selects v1; `--jsonl-version 2` selects the GUI protocol for frames, images, host actions and input. The API uses its own output and input handling. See the [v1 API](jsonl-api.md) and [v2 GUI protocol](gui-protocol.md).

## GUI and translation service

The GUI launches the JSONL v2 game runtime as a child from the same pyz. **Translation → Translation settings…** configures a separate translation process. There is no need to copy `tools/` or `examples/`. **PyEmuera → Restart in CLI…** starts the game from scratch. Unsaved progress is lost.

Run `python PyEmuera.pyz --translation-jsonl` for the translation service alone. Add `--profile PATH` to load an external file at startup. Use `--translation-profile PATH` with `python -m tools.reference_gui` from an extracted runtime ZIP or source checkout.

With translation enabled, right-click text or a button to translate it. At `WAIT` prompts use Shift+right-click, since an ordinary right-click controls the game. During `INPUTMOUSEKEY`, the game receives the right-click. [GUI controls](gui-jsonl.md) · [Translation requests and replies](translation-jsonl.md)
