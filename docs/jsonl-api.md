# JSON Lines external API

PyEmuera 3.5.0 · [日本語](jsonl-api_ja.md)

Protocol version: pyemuera.jsonl.1.

For a graphical frontend, use [GUI protocol v2](gui-protocol.md). For translating displayed text, see the [translation service](translation-jsonl.md).

In the 3.5.0 development build, start the standalone runtime service with `--jsonl-api`. Omitting the version or adding `--jsonl-version 1` selects v1. Do not combine it with `--gui`, `--cli` or `--translation-jsonl`. A game path alone starts the regular CLI. The process reads one JSON object per line from standard input and writes one JSON object per line to standard output. Game text, prompts, and diagnostics stay inside response fields.

The API runs over local process pipes and uses the normal game loader, console, and VM.

## Quick start

To start the API for your own game, run the following command.

```sh
python PyEmuera.pyz "variant-folder" --jsonl-api
```

The source edition includes example clients for the bundled Walkbook game. The runtime ZIP has the same game at `sample`.

```sh
python PyEmuera.pyz examples/smoke --jsonl-api
python docs/jsonl-example.py PyEmuera.pyz examples/smoke
node docs/jsonl-example.mjs python PyEmuera.pyz examples/smoke
```

The first command starts the protocol directly. The [Python](jsonl-example.py) and [Node.js](jsonl-example.mjs) clients read the first wait, inspect state, choices and `RESULT`, submit integer `9` to quit the sample, and request shutdown. The sample's title menu is plain text, so its choice list is empty. Use `python3` in place of `python` where needed.

## Request and response example

Use the session string from `hello` and the integer revision from `input_wait` (or a fresh state snapshot). For a session named `example` at revision 1:

```json
{"protocol":"pyemuera.jsonl.1","session":"example","id":"play","method":"input","params":{"revision":1,"value":{"type":"integer","value":"9"}}}
```

Match replies by `id`. Successful payloads are under `result`; errors carry `error.code` and `error.message`. Events can arrive between replies. `input_wait` announces a new wait, `session` reports game exit or failure, and `eof` and `interrupt` describe pipe closure and host interruption. Launch a separate process for each session.

## Messages

Send `protocol`, `session`, `id`, `method`, and `params` in each request. Use `pyemuera.jsonl.1` as the protocol, the session string from `hello`, and a non-empty string as the request ID. Use `{}` for methods without parameters.

Each process accepts only its own session ID. Sending an input with another process's ID returns `unknown_session`, even when both games are waiting at the same revision. The pending input remains available to the correct session.

The process first writes a hello object. It then writes event objects when the game reaches input, exits, fails, or receives EOF. A request receives either a result object with ok true or an error object with ok false.

## Phases and revisions

hello reports revision 0. The session then moves between these phases: starting (loaded, not yet at a wait), input (an armed wait), running (an accepted value is executing), exited (the game ended normally), error (the game failed), and closed (an explicit shutdown closed a live session).

A revision identifies one wait. It increments when a new wait is published, when the game exits or fails, and when shutdown or EOF closes a live session. Accepting an input does not change the revision: the input response and later get_state calls report phase running with the same revision and no input field, until the next input_wait event or a terminal event. A timed wait that expires without a client value resolves the same way: the phase becomes running at the expired wait's revision, and get_state during that window reports running without input information. While the game runs, further input requests receive not_waiting.

Phase, revision, input availability, choices, and wait information always come from one serialized transition. An accepted value can therefore never leave the previous wait published in get_state while the game is executing.

The envelope revision for a state or choice response identifies the snapshot it carries. A transition after that snapshot has its own event and revision.

Once a shutdown response or an eof event has closed the session, the close is final. If the game was still executing (for example inside a long AWAIT whose worker join timed out), the abandoned tail stops silently: the phase stays closed, the revision keeps the value of the close transition, and no later session event reopens the wire.

## Methods

get_state, get_choices, get_variable, get_range, and resume only read the current session. Repeating them does not change revision, phase, output, variables, input count, or the VM random state. get_variable accepts a variable name with literal integer indices only. A name containing RAND or another evaluated index is invalid_variable and does not evaluate that index. An index outside the array or character range is also invalid_variable and does not write a default value.

get_state returns the current phase, revision, output, choices, and error. get_choices returns the button IDs and values that can be submitted at the armed wait, including eligible choices printed before the latest 20 rows. Choice lists are under `result.choices`. Both methods return an empty choice list outside an armed wait. Each choice has a display-derived id (choice-1, choice-2, ...), the current wait revision, a label, and a typed value. get_variable takes name and returns the variable name, type, and value under `result.variable`. Integer values are returned as decimal strings in the value field, so JavaScript clients preserve the full signed 64-bit range without Number precision loss. Python clients convert with int(result["variable"]["value"]). String values stay JSON strings, including Japanese text, newlines, and control characters.

At each wait, the API lists displayed buttons whose typed values the current input accepts. Eligible buttons printed before earlier inputs remain available while they are displayed. Filtering preserves the IDs assigned to displayed buttons, so a list can have gaps such as choice-2 without choice-1. Each returned ID carries the current revision. A choice submitted with an older revision is rejected with stale_revision, and an id absent from the current list is invalid_input.

`get_range` reads a window of an ordinary one-dimensional array. Supply `name`, `offset`, and `count`. The offset is a zero-based index. A count from 0 through 100 is accepted. A window extending past the last element ends at the array boundary. An offset equal to the array length returns an empty window. A larger offset returns `invalid_variable`. The `result.range` object includes name, type, dimensions, requested offset, actual count, and values. Variable names follow the engine's case-insensitive lookup. Character arrays, REF aliases and special variables such as TARGET are ineligible regardless of spelling.

Use `error.code` to handle errors. Invalid envelopes can return `invalid_request`, `protocol_mismatch`, or `unknown_session`. An unknown method returns `unknown_method`. Variable reads before the game is ready can return `not_ready` and unexpected failures return `internal_error`.

input takes the current revision and either a typed value or a choice id. The value is an object whose type is integer or string. For integer input, the value field accepts either a JSON number or a decimal string; use a string for values outside the JavaScript safe integer range. A choice input uses choice set to an id returned with the same revision. The revision must match the current state. A stale revision or an unknown choice is rejected and does not change the game. Input errors follow a fixed precedence: a session in a terminal phase answers session_closed, a request that meets no armed wait (the running phase, or a wait another request already consumed) answers not_waiting, and a request carrying the revision of an older wait answers stale_revision. Concurrent requests can submit at most one value for a wait. A second request receives not_waiting while that wait is being consumed, stale_revision at a newer wait, or session_closed after a terminal transition. resume returns the current state without inventing a second execution engine. shutdown closes the session. If a game is waiting for input, shutdown cancels that API wait without reporting E_INPUT_EOF or emitting a session failure event. Errors already reported by the game remain in the final shutdown response and retain a failure process exit status.

An empty value with the wait's own type is the wire form of an empty Enter: {"type":"integer","value":""} at an integer wait, {"type":"string","value":""} at a string wait. The engine then applies the ordinary CLI semantics, so the client never has to know or guess the command default: INPUT 7 records RESULT 7, INPUTS without a default records an empty RESULTS, a timed input keeps its deadline (an empty Enter at TINPUT leaves the timer running), and a one-character input takes its default. Whitespace-only values for an integer wait are rejected with invalid_input, matching the CLI integer parse. A defaultless integer wait also rejects the empty value with invalid_input without consuming the wait: the CLI host answers an empty Enter there with a re-prompt, which is a host-side read loop rather than a game state change, so the API refuses the value and keeps the same revision armed.

## EOF, interruption, and timeout

EOF on standard input closes the session. The process closes the input queue, waits for the worker to finish, and emits a final eof event whose phase is exited, closed, or error (never a lingering input phase). No further input requests are accepted after EOF. If the session had already exited or failed before EOF, the final event reports that prior terminal state. The eof event is the last message; the process exits with code 0 for a normal exit and 1 for an error. EOF while a game is waiting for input remains an E_INPUT_EOF error. It is distinct from an explicit shutdown request, which cancels the API wait without creating that error. A request that cannot be parsed is rejected with invalid_json.

A timed input keeps its deadline while the API waits. If the client does not submit a value before that deadline, the session uses the command's default and records a timeout. It does not invent a successful client input. A host interruption observed by the CLI interrupt owner ends the wait as an error event named interrupt, with phase error and code E_INTERRUPTED. With the request pipe still open, the standalone process emits the interrupt event and exits with code 130. No additional request or EOF is required. A request dispatched to an interrupted session receives the interrupted error. The wire encoding is UTF-8.

## Contract regression tests

Run `python -X utf8 -m unittest discover -s tests -p test_jsonl_api.py` from the source root. The table links protocol behavior to its implementation and selected regression tests. Test names below belong to the `JsonlApi` class.

| Behavior | Implementation in `pyemuera/jsonl_api.py` | Tests in `tests/test_jsonl_api.py` |
|---|---|---|
| Repeated reads preserve game state and RNG. Variable indices must be literal and in bounds. | `_dispatch`, `_pure_ref`, `_variable` | `test_reads_do_not_change_session`, `test_array_ranges_are_exact` |
| Array windows require both bounds and an eligible variable. | `_range` | `test_range_requires_an_explicit_window`, `test_range_rejects_ambiguous_arrays` |
| Choice IDs cover the displayed list and require the current revision. | `_choices`, `_choice_text`, `_accept_input` | `test_choice_ids_cover_the_whole_list`, `test_choice_id_uses_the_current_revision` |
| A wait accepts one input from its own session, including input sent immediately after notification. | `_handle_line`, `_wait_for_input`, `_submit_input` | `test_immediate_input_at_event_is_accepted`, `test_foreign_session_cannot_consume_wait_at_same_revision`, `test_concurrent_input_accepts_one_value` |
| Signed Int64 values and Unicode strings round-trip. Standard output carries JSON Lines. | `_input_text`, `_typed_value`, `_emit` | `test_int64_values_roundtrip_as_decimal_strings`, `test_normal_path`, `test_stdout_is_only_json` |
| EOF, explicit shutdown, timeout and host interruption have distinct outcomes. | `_finish_eof`, `_shutdown`, `_ApiInput`, `_check_interrupt` | `test_eof_process_status_reflects_game_result`, `test_shutdown_preserves_preexisting_game_error`, `test_timed_input_expires_without_a_client_value`, `test_interrupt_during_wait_is_not_a_successful_result` |
| An accepted input reports the running phase until the next wait or a terminal state, and state snapshots never replay a consumed wait. | `_accept_input`, `_wait_for_input`, `_run_game_body` | `test_running_phase_is_reported_while_the_game_executes`, `test_state_transitions_over_a_real_process` |
| An empty value is an empty Enter with the CLI default, empty-string, deadline, and one-character semantics; a defaultless integer wait rejects it without consuming the wait. | `_input_text`, `_install_timeout_deadline` | `test_empty_enter_submits_the_command_default`, `test_empty_string_input_without_default_returns_empty`, `test_empty_timed_input_keeps_its_deadline`, `test_empty_enter_at_one_character_input_uses_its_default`, `test_empty_integer_without_default_is_rejected_without_consuming_the_wait` |
| Eligible displayed buttons remain consumable at later waits, and choice lists are empty outside input waits. | `_choices`, `_choice_text` | `test_displayed_buttons_remain_valid_choices_at_later_waits`, `test_choice_ids_keep_display_positions_across_typed_waits` |
