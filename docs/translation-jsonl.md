# Translation JSONL for GUI clients

[日本語](translation-jsonl_ja.md)

A GUI uses two child processes. The game publishes original display nodes and accepts input through the [runtime GUI API](gui-jsonl.md). The translation service accepts selected nodes and returns text overlays asynchronously. Draw and acknowledge the game frame immediately. A player can advance a page or answer a timed prompt while translation is still running.

## Start the service

Use the first command from an extracted runtime package, or the second from a source checkout. Start one translation process per active game and keep its standard input open.

```sh
python PyEmuera.pyz --translation-jsonl --profile examples/translation/local-plamo3.json
python run_pyemuera.py --translation-jsonl --profile examples/translation/local-plamo3.json
```

The service also starts with `--translation-jsonl` alone. Wait for `type:"hello"`; it advertises `protocol:"pyemuera.translation.1"`, the seven methods, status and `profile_generation`. Generation starts at `"0"` without a profile and at `"1"` with a valid startup profile. An invalid startup profile produces an error with `id:null` and exit code 2.

Use UTF-8 JSON, one object per line, followed by LF. Flush each request and continuously drain stdout on a reader thread or event loop. Keep stderr separate. Each request has a client-chosen `id` (integer or string of up to 256 characters), `method` and an object `params` (defaults to `{}`). The optional `protocol` must match when supplied. Use a distinct ID for each outstanding request. The request line limit is 1 MiB, including LF.

The following Python adapter takes either engine path above. Call `start_translation(engine, None)` for the exchange below. Drain `inbox` on the GUI event loop (`None` means EOF); have a single I/O producer call `send` so requests stay in order.

```python
import json
import queue
import subprocess
import sys
import threading


def start_translation(engine, profile):
    args = [sys.executable, str(engine), "--translation-jsonl"]
    if profile is not None:
        args.extend(["--profile", str(profile)])
    child = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    inbox = queue.Queue()

    def read_stdout():
        try:
            for line in child.stdout:
                inbox.put(json.loads(line.decode("utf-8")))
        finally:
            inbox.put(None)

    threading.Thread(target=read_stdout, daemon=True).start()
    return child, inbox


def send(child, request_id, method, params):
    msg = dict(protocol="pyemuera.translation.1", id=request_id, method=method, params=params)
    child.stdin.write((json.dumps(msg, ensure_ascii=False) + "\n").encode("utf-8"))
    child.stdin.flush()
```

## From a game frame to an overlay

In this example, start **without** a profile. Send this line, using the model ID actually served by LM Studio. Wait for the response to request 1 and keep its `result.profile_generation`.

```jsonl
{"protocol":"pyemuera.translation.1","id":1,"method":"configure","params":{"profile":{"id":"local-plamo3","transport":"openai_completions","base_url":"http://127.0.0.1:1234/v1","model":"plamo-3-translate-2b","prompt_profile":"plamo3_translate","source_lang":"ja","target_lang":"en","max_tokens":192}}}
```

The GUI has received a score label and its value in two styled nodes on the same logical line. Send their public IDs and revisions in display order. `demo` and the counters below stand for values received from the runtime.

```jsonl
{"protocol":"pyemuera.translation.1","id":2,"method":"observe","params":{"session":"demo","epoch":"1","nodes":[{"node_id":"8.0","node_revision":"2","type":"text","logical_line_id":"8","text":"得点 "},{"node_id":"8.1","node_revision":"2","type":"text","logical_line_id":"8","text":"12"}],"deleted":[],"visible":["8.0","8.1"],"stable":"input"}}
```

Two records from a possible exchange are shown below. The first acknowledges scheduling. The second supplies the translated fields. The wording depends on the provider. Events can arrive before their request acknowledgement: dispatch replies by `id` and job events by `job_id`. The service's `seq` belongs to this pipe.

```jsonl
{"protocol":"pyemuera.translation.1","type":"result","id":2,"ok":true,"result":{"job_ids":["job-1"],"queue_full":0,"profile_generation":"1"}}
{"protocol":"pyemuera.translation.1","type":"event","event":"translation.result","seq":"3","job_id":"job-1","target":{"session":"demo","epoch":"1","node_id":"8.0","node_revision":"2"},"source_refs":[{"node_id":"8.0","node_revision":"2"},{"node_id":"8.1","node_revision":"2"}],"profile_generation":"1","source_text":"得点 12","translated_text":"Score 12","target_lang":"en","overlays":[{"node_id":"8.0","node_revision":"2","field":"text","text":"Score "},{"node_id":"8.1","node_revision":"2","field":"text","text":"12"}],"cached":false}
```

These two functions can be used in a frame callback and a translation event callback. Supply a completed `display.snapshot`, the node IDs visible in the GUI, and the IDs removed from its document. Index the **current** nodes by `node_id`. Retain accepted results as groups with their `source_refs`; recheck them on each new frame and discard the whole group if any member becomes stale. During a profile switch, suspend overlay application, clear old overlays, then store the generation from the successful `configure` response and observe the current frame again.

```python
def observe_params(session, epoch, snapshot, visible_ids, removed_ids, stable):
    return {
        "session": session, "epoch": epoch,
        "nodes": snapshot["nodes"], "deleted": list(removed_ids),
        "visible": list(visible_ids), "stable": stable,
    }


def overlay_for(event, session, epoch, generation, current_nodes):
    if event.get("event") != "translation.result":
        return None
    target = event["target"]
    if (target["session"], target["epoch"], event["profile_generation"]) != (
        session, epoch, generation
    ):
        return None
    for ref in event["source_refs"]:
        node = current_nodes.get(ref["node_id"])
        if node is None or node["node_revision"] != ref["node_revision"]:
            return None
    return {(p["node_id"], p["field"]): p["text"] for p in event["overlays"]}
```

Paint the returned fields in a separate pane or as a presentation overlay. Use the original nodes for style, positions, hit testing and typed button values. A field is a path into a display node, such as `text`, `title`, `label` or `spans.0.text`. Keep these paths in the overlay map. The runtime continues to receive the player's original input and owns ERB variables, saves, HTML readback and OUTPUTLOG.

## Requests and events

| Method | Parameters and result |
| --- | --- |
| `configure` | Supply a complete `profile` object on first use, or reuse the current one. Top-level `source_lang` and `target_lang` inside `params` override the profile languages. Other service settings are `auto` (default true), `output_mode` (`separate` by default, or `replace`), `context` (default empty), `protected_terms` (up to 256 strings, 1–256 characters each), and `debounce_ms` (default 250, range 0–60000). Omitted service settings retain their values, including context when switching profiles. Returns `profile_generation` and `target_lang`. The GUI implements the chosen rendering mode. |
| `observe` | Requires `session` and `epoch`. Send `nodes` to insert/update and `deleted` to remove IDs. Omission from `nodes` alone retains an existing node. `visible` is the current list of visible IDs; `true` selects the nodes in this update, `false` selects none. Update visibility on scroll. `stable` accepts a boolean or `input`, `key`, `page`, `printw`, `timed`. Send it with a changed frame; a change without it clears the stable flag. Returns `job_ids`, an integer `queue_full` count and `profile_generation`. |
| `submit` | Explicit selection. `target` contains `session`, `epoch`, `node_id`, `node_revision`. For an observed node, narrow its units by exact `source_refs` and/or `source_text`; `unit_index` selects among the matches (default 0). For a new standalone target, supply `source_text` and omit `source_refs`. Optional `context` overrides the job context. Returns `job_id`; a matching live job can be promoted and reused. |
| `cancel` | Supply one selector: `job_id`, a full `target` (any contributor), or `profile_generation`. Returns `cancelled`, a list of job IDs. An empty list means there were no matching live jobs. |
| `get_status` | `{}` returns `configured`, `profile_generation`, languages, `output_mode`, `queued`, `busy_workers`, `workers`, `queue_limit`, `cache_entries`, `cache_limit`, `last_error`, `closed`, `probing`, and the last `probe` for this generation, or null. `configured` means the profile passed local validation. |
| `probe` | `{}` checks the selected endpoint without sending any game text. The response uses the original request ID. Check both the reply and its result fields as described below. |
| `shutdown` | `{}` cancels outstanding jobs and replies `{"closed":true}`. Drain stdout through EOF and reap the child. Closing stdin also closes the service. |

Use strings for `session` and `node_id` (1–256 characters). Use unsigned decimal **strings** for `epoch` and `node_revision` (up to 32 digits, no leading zeros except `"0"`). Keep the returned `profile_generation` as a string. An observation accepts at most 4096 nodes and deletions combined. The retained document has a limit of 4096 nodes and 1,048,576 extracted text characters. Each job allows 65,536 source characters and 1024 parts.

For example, the explicit selection below identifies the score sentence through its second node. The following cancellation can return an empty list if the cache already supplied the answer.

```jsonl
{"id":3,"method":"submit","params":{"target":{"session":"demo","epoch":"1","node_id":"8.1","node_revision":"2"},"source_text":"得点 12"}}
{"id":4,"method":"cancel","params":{"target":{"session":"demo","epoch":"1","node_id":"8.1","node_revision":"2"}}}
{"id":5,"method":"observe","params":{"session":"demo","epoch":"1","deleted":["8.0","8.1"],"visible":[],"stable":"page"}}
{"id":6,"method":"get_status","params":{}}
{"id":7,"method":"shutdown","params":{}}
```

Each accepted job emits `translation.queued`, optionally `translation.started`, and one terminal event: `translation.result`, `translation.failed` with `error.code`, or `translation.cancelled` with `reason` (`requested`, `display_changed`, `profile_changed`, or `shutdown`). All carry `job_id`, `seq`, `target`, `source_refs` and `profile_generation`. A rejected request uses `type:"error"`, `ok:false`, `id` and `error.code`; malformed requests can have `id:null`. Typical request errors include `invalid_profile`, `not_configured`, `stale_target`, `stale_revision`, `stale_epoch` and `queue_full`.

## Selection, cache and cancellation

Adjacent compatible text nodes with the same `logical_line_id` (or explicit `paragraph_id`) and language can form one sentence after PRINT, branching and variable expansion. Style boundaries survive as separate overlay fields. Buttons and tooltips have their own units. Auto mode selects visible natural text at stable points; tagged status text can run after the debounce interval. A matching `lang` (or the configured source language when absent) suppresses automatic translation into that same language. Use `submit` for a manual selection.

The service protects span boundaries, known numeric and identifier patterns, gauges, layout whitespace and configured literal terms before sending text. It verifies the markers on return. A missing, duplicated or reordered marker yields `token_mismatch`. Keep the original visible on failure. An HTTP error or a refused, truncated, blank or malformed output produces a failed job; inspect `error.code` (for example `auth`, `quota`, `rate_limit`, `unsupported_model`, `connection`, `timeout`, `truncated` or `invalid_response`).

The CLI has one worker, 128 pending slots and a 256-entry in-memory least-recently-used cache. Manual work has priority, followed by visible work. If an observation reports overflow, observe the still-relevant units again when capacity becomes available. A successful result carries `cached:true` on a hit. The key covers normalized profile settings (endpoint, model, languages, prompt and glossary ID), context, protected terms, text and part boundaries. New node IDs can reuse a matching translation. Failures and late results never populate the cache. Restarting clears it.

Jobs retain their configuration at submission. A configuration change advances the generation and cancels existing jobs. A changed or deleted contributor, or a switch of session/epoch, invalidates affected results. The absolute deadline includes queue time. Cancellation suppresses result application immediately; an in-flight synchronous HTTP call can occupy the worker until it returns. `busy_workers` can therefore stay at 1 after a cancellation or `deadline_exceeded`. Continue servicing game input and frame acknowledgements throughout.

## Provider profiles

A profile is a UTF-8 JSON object. Required fields are a nonempty `id`, `transport` and `base_url`. Both OpenAI-compatible transports also require `model`. Language codes default to `ja` and `en`. A base URL may contain a deployment prefix and an optional trailing `/v2` (DeepL) or `/v1` (OpenAI-compatible). Credentials in the URL, query strings, fragments and unknown profile fields are rejected.

| Transport and example | Translation and probe |
| --- | --- |
| `deepl` · [DeepL Free](../examples/translation/deepl-free.json) | `POST /v2/translate` with JSON `text[]`, uppercase language codes, optional `context` and `glossary_id`. Requires `api_key_env`. The adapter limits batches to 16 segments and 128 KiB of encoded request body. Probe reads `GET /v3/languages?resource=translate_text` and returns `source_languages` and `target_languages`. |
| `openai_chat` · [OpenAI](../examples/translation/openai.json) | `POST /v1/chat/completions`; `prompt_profile:"generic_translation"`. The system message expands `{source_lang}` and `{target_lang}` in `system_prompt` and appends optional context. The user message contains the protected text. Probe reads `GET /v1/models` and checks the exact model ID. |
| `openai_completions` · [PLaMo 2](../examples/translation/local-plamo2.json) · [PLaMo 3](../examples/translation/local-plamo3.json) | `POST /v1/completions` with the model-specific raw `prompt`. Select `plamo2_translate` (default) or `plamo3_translate` explicitly to match the model. PLaMo 2 has language names for `ja` and `en`; add other supported names with `language_names`, e.g. `{"fr":"French"}`. Nonempty context yields `unsupported_context` with PLaMo 2. PLaMo 3 takes language codes and optional context. Both reject the reserved string `<\|plamo:` in text/context. |

For chat or raw completions, `temperature` accepts 0–2 and `stop` accepts up to four nonempty strings. Raw profiles default to temperature 0 and model-specific stops. Use a positive `max_tokens` **or**, for chat only, `max_completion_tokens`. DeepL accepts `glossary_id`. The default request timeout is 45 seconds and the whole-job deadline is 90 seconds; set `request_timeout_seconds` and `max_job_seconds` to positive numbers up to 86400. `max_attempts` defaults to 1. With 2, a rate limit or transient service error can receive one retry within the remaining deadline, respecting `Retry-After`. Ambiguous timeouts do not trigger an automatic repost.

### LM Studio readiness

Load the translation model in LM Studio and select its served model ID in the profile. Start the local server, then send:

```jsonl
{"id":"check","method":"probe","params":{}}
```

For a loopback raw-completions endpoint, the service searches PATH for `lms.exe` on Windows or `lms` elsewhere. If found, it runs `lms server status --json --quiet`. When status explicitly reports stopped **and** the profile sets `"lms_start":true`, it runs `lms server start --port PORT` using the configured URL port and checks status again. The default is false. The helper manages server startup only; the operator selects and loads the model. HTTP probing still works when the CLI is absent.

Read `lms_available` and, when present, `lms_server_running` and `lms_server_port` separately from `http_ready` and `model_available`. A loopback probe can return `ok:true` with `http_ready:false`, `model_available:null` and an `error` code. A model listing establishes visibility; use one short neutral `submit` to confirm inference. `probe_busy` or `provider_busy` means another probe or HTTP operation holds capacity.

### Credentials and text leaving the GUI

Set `api_key_env` to the **name** of an environment variable inherited by the child, such as `DEEPL_AUTH_KEY` or `OPENAI_API_KEY`. The adapter reads the value for the HTTP request and sends it in the Authorization header. The profile fingerprint omits the credential variable name and value. Authenticated non-loopback endpoints require HTTPS; redirects are rejected and loopback requests bypass proxies.

The reference GUI lets players select a service and enter its key in a masked field. A custom GUI can likewise supply that value in the environment of the translation child for the selected endpoint. Default to keeping any existing key and ask before changing persistent settings.

The selected provider receives the protected display text and any supplied context. `protected_terms` masks literal matches in the display text; separately supplied context goes to providers that accept it. Request traces and `translation.result` can contain the original and translated text. For diagnostics, record job IDs and error codes when the text itself is unnecessary.

## Fixed runtime examples

| Fixture | What a GUI should preserve |
| --- | --- |
| TF01 / TF02 | Join styled, expanded `Open/Mira/17`; preserve the integer `7` and string `"7"` behind their respective button labels. Use the node's public type for a numbered line. |
| TF03 / TF04 | Pass the command `go n`, a name and empty Enter back to the game unchanged. Translate a score label while preserving `12/30`, the gauge and column spacing. |
| TF05 / TF06 | Translate the map tooltip and centered bold heading. Preserve map glyphs, raw HTML and `HTML_GETPRINTEDSTR` when redisplayed. |
| TF07 / TF08 | Handle two successive PRINTW waits, discard translations for removed pages, and allow timed input to expire to `17` or accept a player's `23` while HTTP is busy. |

In the source checkout, `tests/fixtures/translation_runtime/README.md` lists the original source locations and how to open each route. Run `tests/test_translation_runtime.py` against a loopback HTTP fixture with the following command.

```sh
python -B -S -m unittest discover -s tests -p test_translation_runtime.py -v
```
