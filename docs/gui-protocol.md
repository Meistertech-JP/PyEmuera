# PyEmuera JSONL v2 wire protocol

[日本語](gui-protocol_ja.md) · [Reference GUI user guide](gui-jsonl.md)

A frontend starts one runtime child per game, sends requests on its stdin and reads results and unsolicited events from stdout. Keep stderr separate for diagnostics. Use a continuously running reader, including while a GUI dialog is open or a request is pending. The VM may need an answer from the host to finish the very request the client is waiting for.

```sh
python PyEmuera.pyz "variant-folder" --jsonl-api --jsonl-version 2
```

From a checkout, substitute `run_pyemuera.py` for `PyEmuera.pyz`. Add `--debug` at launch for the debug window operations. `--jsonl-api` alone selects v1. The translation service uses its own process and protocol.

## Connect and identify messages

Read the entire `type:"hello"` record first. It contains `protocol:"pyemuera.jsonl.2"`, a fresh `session` UUID string, initial `epoch:"1"`, `capabilities` (runtime method names), `required_host_capabilities` and `limits`. An attach starts the game only after capability checks pass. Send the operations your host actually implements in `host_capabilities`. Put any runtime methods your client depends on in `required_capabilities`. Both are arrays of strings. A failed capability check leaves the session detached.

These complete records are selected from a source checkout running `python run_pyemuera.py tests/fixtures/translation_runtime --entry MAIN --jsonl-api --jsonl-version 2`. Replace `SESSION` with the value from hello. Lines 1 and 4 are client requests. The other three came from the runtime. The excerpt omits intervening events. The host in this run supplied a 320 × 120 viewport and deterministic font metrics.

```jsonl
{"protocol":"pyemuera.jsonl.2","session":"SESSION","epoch":"1","id":"attach","method":"client.attach","params":{"host_capabilities":["viewport","font.measure","input.edit"],"required_capabilities":["display.snapshot","input.submit"]}}
{"protocol":"pyemuera.jsonl.2","session":"SESSION","epoch":"1","type":"result","id":"attach","ok":true,"result":{"phase":"starting","input":null,"error":null,"frame_id":null}}
{"protocol":"pyemuera.jsonl.2","session":"SESSION","epoch":"1","type":"event","event":"host.request","seq":"3","request_id":"1","operation":"viewport","params":{}}
{"protocol":"pyemuera.jsonl.2","session":"SESSION","epoch":"1","id":"host-1","method":"host.reply","params":{"request_id":"1","result":{"width":320,"height":120,"dpi":96,"focused":true}}}
{"protocol":"pyemuera.jsonl.2","session":"SESSION","epoch":"1","type":"result","id":"host-1","ok":true,"result":{"request_id":"1"}}
```

Each record is a single UTF-8 JSON object followed by LF. Flush after a write. Escape newlines inside strings. Use finite JSON numbers. Measure line lengths in encoded bytes including the delimiter.

| Record | Fields and correlation |
| --- | --- |
| Client request | `protocol,session,epoch,id,method,params`. Use a fresh nonempty string `id` (up to 256 characters). `params` is an object, default `{}` when omitted. |
| Result | `type:"result",id,ok:true,result` plus `protocol,session,epoch`. Match `id` to your pending request. |
| Error | `type:"error",id,ok:false,error:{code,message}` with the same envelope. `id` may be null for malformed input. |
| Event | `type:"event",event,seq` with `protocol,session,epoch`. Event fields are at the top level. `seq` counts events across epochs, beginning at `"1"`. Results and hello have no `seq`. |

Treat identifiers as strings. `epoch`, `seq`, `input_id`, `request_id`, frame IDs and revision counters travel as decimal strings. Node, row and asset IDs can contain punctuation. Give each outgoing `host.reply` its own request `id` and echo the runtime's `request_id` in `params`. Events may arrive before the result of a request. The runtime does not deduplicate repeated mutations by request ID.

### Limits in hello

| Key | Current value | Unit and use |
| --- | ---: | --- |
| `max_line_bytes` | 1048576 | Encoded bytes per JSONL record |
| `asset_chunk_bytes` | 196608 | Maximum raw bytes per chunk, before Base64 |
| `pending_bytes` / `control_reserve_bytes` | 8388608 / 65536 | Output buffer budget / space reserved for control |
| `unacked_frames` | 2 | Frames outstanding before the producer waits |
| `snapshot_bytes` | 8388608 | Serialized viewport budget for a snapshot and for outstanding snapshots together |
| `history_bytes` | 2097152 | Retained log suffix budget per snapshot |
| `asset_pin_bytes` | 134217728 | Byte budget for live and frame-pinned image generations |
| `upload_bytes` | 134217728 | Upload storage budget including one coverage byte per pixel-data byte |
| `host_timeout_ms` / `upload_timeout_ms` | 5000 / 30000 | Time for an ordinary host operation / a complete pixel operation |
| `shutdown_ms` | 1000 | Bounded shutdown budget in milliseconds |

Use the advertised limits. Bound outstanding requests as well as queued frame data. A full VM command queue can end the session with `request_queue_full`.

## Present a frame

For hover text, use the pointed node's `title`. If no text button is under the pointer, an opaque positive button-map value can select a matching scene layer's `tooltip`. The snapshot's `tooltip` object contains ERB overrides: `delay` and `duration` in milliseconds, and `foreground` and `background` as 24-bit RGB integers. Missing fields use host defaults. A zero duration uses the normal host tooltip lifetime. Cancel pending hints when the pointer leaves or its target disappears.

1. Collect `asset.created`, `asset.changed`, `asset.deleted` and `display.patch` events. Stage changes until `frame.present`. Presentation can occur during ordinary execution, on a forced redraw, at `AWAIT 0`, at input and at normal game end. Font and viewport requests can precede the first frame even under `REDRAW 0`.
2. On `frame.present`, use its `frame_id,snapshot_id,document_revision,layout_revision`. A small first frame may carry the whole viewport. A compact commit carries references and may include `scene`. A simple correct client always calls `display.snapshot` with the supplied `snapshot_id`. Continue answering host requests while assembling it.
3. Acquire missing asset generations for this frame, compose the viewport offscreen and show it atomically. Send `frame.ack {"frame_id":"…"}` once after presentation. Ack releases that frame's pins. Older unacknowledged snapshots remain readable. The current snapshot remains readable after ack until replaced. Service the last frame even if `session.ended` has arrived.
4. Retain caches keyed by session, epoch and identity/revision. A pending old frame can still reference an asset after a deletion event or slot reuse. Once its last pin is released, an obsolete generation can disappear. Missing a patch base calls for a snapshot of the committed frame.

`display.subscribe` takes `enabled` (boolean, initially true) and optional `scroll_y` (nonnegative integer pixels or null to follow the bottom). It returns `{enabled}`. Disabling patches still delivers frame commits. A patch with `operation:"patch"` names its `base_frame_id` (null on the first). For each of `nodes` and `rows`, delete the IDs in `remove`, replace/insert complete entries in `upsert` and, when non-null, apply the ID list in `order`. A replaced row contains its fragments. `operation:"snapshot"` directs the client to fetch the snapshot. Patches describe nodes and rows. Fetch the committed snapshot for complete viewport, scene and hit-region metadata.

A snapshot has `width,height,content_height,scroll_y,background,history_first,nodes,rows,hit_regions,scene` and the commit identifiers. It contains intersecting viewport rows. Coordinates in rows and hit regions are document pixels; subtract `scroll_y` when painting. Rows carry `row_id,logical_line_id,y,height,alignment,pending,fragments`. Each fragment identifies `node_id,start,end,x,y,width,height`. Slice node text by Unicode code points with exclusive `end`; JavaScript clients must account for UTF-16 surrogate pairs. Use supplied geometry and clipping. The runtime has already measured and wrapped the text.

Nodes carry `node_id,node_revision,logical_line_id,type,text,style`. Style includes family, pixel size, color, focus color and font attributes. Preserve button `button_id,value_type,value,title` when present, including on a visual element. Text, buttons, image sprites and shapes may share a row. Images can specify normal and selected graphics (`src,srcb,selected`), crop and signed geometry. `scene` contains asset descriptors, named sprites, ordered layers, a button map and `animation_timer_ms`. Layers carry position, depth, normal/selected graphics, button and tooltip. Respect bottom-relative layer positions. For animated sprites use the committed `current_frame` index into `frames`, each with an asset reference, crop, position and `duration_ms`. A null index has no current image. The runtime issues timer presentations during eligible untimed input; timed input and ordinary execution do not grant a free-running repaint timer.

## Read snapshots, history and resources

| Method | Request parameters | Result |
| --- | --- | --- |
| `display.snapshot` | Optional `snapshot_id` (alias `frame_id`), otherwise current. Optional `offset,length`. | The viewport object for a small default read, otherwise a chunk of its serialized JSON. |
| `display.history` | Same identity, `cursor` as a decimal string (omit to start), `limit` as 1–100 rows (default 100). Supply `offset` to request chunks. | `snapshot_id,first_cursor,next_cursor,has_more,lines,current`. `lines` are completed log rows; `current` is the open log buffer. |
| `asset.describe` | `asset_id` and optional `asset_revision` (omit for latest). | `asset_id,asset_revision,width,height,format,source_format,stride,alpha,total_bytes,updated_rect`. File resources may include `source_sha256`. |
| `asset.read` | `asset_id,asset_revision,offset,length`. | Same asset identity, `offset,length,total_bytes,encoding:"base64",data`. `length` is the number of bytes actually returned. |

Keep `snapshot_id` fixed across chunks and history pages. For history, also keep `cursor` and `limit` fixed until that page is decoded. `history.truncated` supplies `snapshot_id,first_cursor` when the oldest retained cursor advances. Start the next page at `next_cursor` while `has_more`. The snapshot's `history_first` belongs to the display row model. Use `first_cursor` from the history API for log paging. The immutable history page reflects the log at that frame, including clear/reuse operations and physical line retention.

For predictable snapshot reads start with `offset:0,length:196608` (or the advertised limit). JSON chunks return `encoding:"base64-json-utf8",offset,length,total_bytes,next_offset,data` plus identity. Check identity, total and offset on every response. Base64-decode each chunk independently, concatenate bytes, then parse UTF-8 JSON once after `next_offset:null`. For pixel reads stop at `offset + length == total_bytes`. Pixel data is straight-alpha RGBA8 in R,G,B,A byte order, with `stride = width * 4`. `updated_rect` is `[x,y,width,height]` relative to the bitmap. Pixel reads address byte offsets in the entire generation.

### Optional host upload for `image.draw`

Advertising `image.draw` enables a host path for `GDRAWG`. The `host.request` supplies `source,destination` descriptors readable by `asset.read`, `target,crop` rectangles, `color_matrix` (null or 5 × 5 integers in units of 1/256), and `upload`. The host returns the entire destination bitmap. Its declaration identifies the destination's **existing** generation, checked again at commit.

Below are four `params` objects for separate `host.reply` requests in an illustrative two-pixel transfer. Copy `request_id` and the full declaration from the actual event. Give each request a new envelope ID.

```jsonl
{"request_id":"4","upload":{"action":"begin","asset_id":"g:1","asset_revision":"2","width":2,"height":1,"format":"RGBA8","total_bytes":8}}
{"request_id":"4","upload":{"action":"put","offset":4,"data":"AP8A/w=="}}
{"request_id":"4","upload":{"action":"put","offset":0,"data":"/wAA/w=="}}
{"request_id":"4","upload":{"action":"commit"}}
```

Wait for each result. `put` returns cumulative `received_bytes`. Out-of-order chunks and identical overlaps are accepted. Dimensions are 1–8192 per axis and `total_bytes = width * height * 4`; twice this total must fit `upload_bytes`. A commit verifies coverage and destination generation before installing any bytes. Conflicting overlap, incomplete commit, stale generation, cancel (`upload:{"action":"cancel"}`), or timeout leaves the old image intact. An ordinary `result` cannot complete a pixel request. A failed operation can end ERB execution with a diagnostic. The process test uploads a 257 × 193 bitmap in reverse chunk order and checks the result through `GGETCOLOR`. See `tests/test_graphics_v2_process.py` in the source edition.

## Host services and input

Reply to `host.request` using `host.reply` with `request_id` and exactly one of `result,error,upload`. At most one host operation is active. `host.update` pushes viewport changes; initially both dimensions are required. Subsequent updates can be partial. Send `font_changed:true` after a font change. DPI changes also invalidate measurements. Focus transitions clear cached key state.

| Host operation | Request → host result |
| --- | --- |
| `viewport` (required) | `{}` → `{width,height,dpi,focused}`. Use drawable client pixels, integer dimensions 1–65535, finite positive DPI ≤ 9600 and a boolean focus flag. |
| `font.measure` (required) | `{text,style}` → `{width,height,ascent,descent}` in pixels. Measure the whole string with the requested face, size and attributes. Layout consumes nonnegative integer `width`. |
| `pointer.position` | `{}` → `{x,y}`, current position relative to the viewport's top-left, including outside it. |
| `key.state` | `{keycode}` → `{state}`, signed 16-bit Win32 key state including pressed/toggle bits. |
| `input.edit` | `{text}` → `{text}` after the entry actually contains that exact string. The runtime emits `input.changed` with `text,input_id` (ID can be null). |

`input.requested` publishes `input_id,kind,default`. Use the token from the live wait. A new frame during the wait can keep the same input ID. `input.accepted` consumes it immediately; `input.expired` closes it on timeout. `get_state` returns `phase,input,error,frame_id` and is available before attach. Phases include `detached,starting,running,input,exited,error`. The runtime owns deadlines.

| Method | Parameters and behavior |
| --- | --- |
| `input.submit` | `{"input_id":"1","value":{"type":"integer","value":"7"}}`. Integer input uses signed Int64 decimal **strings**. Use `type:"string"` for string and wait input. Keep strings verbatim. Submit `""` with the expected type for empty Enter; a defaultless integer rejects it. Kinds include `integer,string,one_integer,one_string`, their `timed_` variants, `wait,key_wait,timed_wait` and `mousekey`. Use primitive events for `mousekey`. |
| `input.edit` | `{input_id,text}` edits the current field through the host. The wait remains active. |
| `input.key` | `{keycode,down,state?,keydata?,input_id?}`. `keycode` is VK 0–255, `down` a boolean, optional `state` a signed 16-bit sample, `keydata` the nonnegative WinForms code with modifiers. Omitting `input_id` updates state only. With a current wait, key-up only updates state. Key-down can finish a key wait or a primitive mouse/key wait. |
| `input.pointer` | `{input_id,frame_id,layout_revision,x,y,action,button?,delta?,scroll_y?}`. Send coordinates in viewport pixels, top-left origin, with the **presented** frame and revision. `down` buttons 1–5 correspond to left/middle/right/X1/X2. `wheel` uses signed `delta`. For ordinary input, a left-down on a text button submits its typed value. A hit on an image button map leaves ordinary input active. |

Check `result.accepted` on submit/key/pointer responses. A handled state update can return false. In `INPUTMOUSEKEY` the runtime writes `RESULT:0..4` for button-down as `(1,buttonFlag,x,y-height,mapID)`, wheel as `(2,delta,x,y-height,0)`, key-down as `(3,VK,KeyData,0,0)`, and timeout as `(4,0,0,0,0)`. Missing map ID is −1. Send host coordinates without pre-converting Y.

## Variables, configuration and application controls

`get_variable {"name":"RESULT:0"}` returns `result.variable` with `name,type,value`. Indices must be literals. `get_range {"name":"A","offset":0,"count":4}` reads a supported one-dimensional array (up to 100 entries) into `result.range` with `name,type,dimensions,offset,count,values`. Both preserve integer values as decimal strings.

| Method | Parameters and result |
| --- | --- |
| `config.describe` / `config.get` | `scope` defaults to `main`; `debug` requires debug mode. Describe without a key returns `{scope,items}`. Supply `key` for one descriptor with `key,label,type,default,active,persisted,fixed,scope,file,apply,inventory_id`, plus applicable `choices` or `min,max`. |
| `config.set` | `{key,value,scope?,save_mode?}`. Use the descriptor's type (boolean, integer, RGB array, string or enum choice). Default `save` persists the setting. Read `active` and `persisted` separately. For main settings `save_reboot` (alias `reboot`) also returns `transition.next_epoch`. `config.changed` carries the descriptor under `setting`. |
| `app.state` / `app.actions` | `{}` → application metadata (`title,caption,engine,version,debug,menu_visible`) or `{actions}`. Each action descriptor has `action,enabled,params,inventory_id`. Title changes emit `app.state`. |
| `app.invoke` | `{action,...}`. `reboot,title,exit,reload_all`; `reload_files` with `paths` (1–256 ERB files); `reload_folder` with `directory`; `output_log` with optional `path` (default `emuera.log`); `system_command` with `command` and preferably the current `input_id`. Use game-relative paths. An optional `confirmed:false` cancels. `app.result` carries `action,result` on execution. |
| `debug.describe` | `{}` → debug state and `operations` with per-action availability and parameter names. |
| `debug.inspect` | `kind` is `state,trace,console,watch`. Trace returns `frames` with function, file and line. Console returns `lines,current`. Watch evaluates the requested `expressions` in order and returns a typed value or error for each row. Each refresh evaluates them again, including any increments or ERB function side effects. |
| `debug.invoke` | `open,close,clear,watch_load,watch_save` take `action`. `watch_set` also takes `expressions`, `topmost` takes boolean `value`, and `command` takes `erb_text` at an open debug input wait. Enter an ERB expression, assignment or permitted instruction such as `VARSET`. A successful instruction returns its name, e.g. `{"executed":"VARSET"}`. Input waits, flow control and other instructions prohibited in the v24 debugger are rejected before their arguments run. Monitor `debug.state` and `debug.output` for state and results. |

Read action availability when opening menus. A reboot or return to title responds in the old epoch, then publishes `state.changed` in the new one. Drop old waits, frame/asset/patch caches and host callbacks. Successful reload enters a temporary `key_wait` in a new epoch, then restores the original wait with a fresh `input_id`. A failed reload preflight leaves the original wait active. `app.invoke exit` ends game execution. The source edition exercises these transitions in `tests/host_probe_controls_process.py`.

## Error recovery and termination

| Error code or condition | Client action |
| --- | --- |
| `invalid_json,line_too_large,invalid_request,invalid_params` | Fix the encoding, envelope, parameter type or size. A malformed input line is discarded through LF. |
| `protocol_mismatch,unknown_session,stale_epoch` | Use the selected protocol and session from hello. Discard old-generation work and observe current state. |
| `missing_capability,not_attached,already_attached` | Correct the attach lists or use the existing attachment. A later `E_HOST_CAPABILITY` identifies an operation needed by this game. |
| `stale_input,invalid_input,stale_layout` | Read `get_state` and the current frame. Correct the value or await a fresh user gesture against the visible layout. |
| `stale_snapshot,stale_cursor,stale_frame,E_STALE_ASSET` | Fetch the current snapshot, restart its history cursor, reacquire its asset references. Ack only frames still outstanding. |
| `stale_host_request,host_busy,E_HOST_TIMEOUT,E_HOST_REPLY` | Correlate with the active host operation. Discard late replies. Inspect `diagnostic` and `get_state` if execution failed. |
| `config_fixed,debug_disabled,action_unavailable` | Refresh the descriptor or menu availability. |
| `snapshot_limit,history_line_limit,E_ASSET_LIMIT` | Check advertised budgets and release successfully presented frames. A single oversized frame or line can end execution. |

`session.ended` reports `reason:"normal"` or `"app_exit"` with phase `exited`, or `"game_error"` with phase `error` following a `diagnostic`. The process still serves queries and acknowledgements. Send `shutdown` with `{}` for the final `{phase:"closed",reason:"shutdown"}` response. Drain stdout until EOF and reap the child. Closing stdin also requests termination. If the game is still active, transport termination attempts a final `session.ended` with phase `closed` and reason `shutdown,eof,interrupt,disconnect` or `request_queue_full` as applicable. A closed or unread pipe may prevent delivery. A game already ended need not emit a second end event. Exit status is normally 0, 1 for a retained game error or request queue overflow, and 130 for interruption. Reconcile uncertain writes against current state before deciding on another user action.

## Source edition references

Paths below are relative to the source checkout or extracted source ZIP.

| Contract | Implementation or executable example |
| --- | --- |
| Handshake, interleaving, waits and end-of-game acknowledgements | `pyemuera/jsonl_v2.py`, `tests/test_jsonl_v2_process.py` |
| UTF-8 framing, limits and shutdown | `pyemuera/jsonl_v2_transport.py` |
| Snapshot, patch, history and chunk assembly | `pyemuera/jsonl_v2_frames.py`, `tools/reference_gui/chunks.py` |
| Pixel layout, host measurement and primitive input | `pyemuera/v2_display.py`, `pyemuera/jsonl_v2_input.py`, `tools/reference_gui/tk_host.py` |
| Image generations and uploads | `pyemuera/v2_assets.py`, `tests/test_graphics_v2_process.py` |
| Application, configuration and debug actions | `pyemuera/v2_controls.py`, `pyemuera/v2_debug.py`, `tests/host_probe_controls_process.py` |
