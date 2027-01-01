# PyEmuera JSONL v2 wire protocol

PyEmuera 3.6.0 GUI protocol · [日本語](gui-protocol_ja.md) · [GUI user guide](gui-jsonl.md)

A frontend starts one runtime child per game, sends requests on its stdin and reads results and unsolicited events from stdout. Keep stderr separate for diagnostics. Use a continuously running reader, including while a GUI dialog is open or a request is pending. The VM may need an answer from the host to finish the very request the client is waiting for.

```sh
python PyEmuera.pyz "variant-folder" --jsonl-api --jsonl-version 2
```

This command starts only the runtime. `--jsonl-api` alone selects v1. Add `--jsonl-version 2` for v2. Do not combine it with `--gui`, `--cli` or `--translation-jsonl`. From a checkout, substitute `run_pyemuera.py` for `PyEmuera.pyz`. Add `--debug` at launch for debug operations.

The bundled GUI launches this runtime using the same Python interpreter and pyz. Translation uses a separate child and [its own protocol](translation-jsonl.md). The frontend manages the interface language and translation pane layout and appearance locally. These preferences stay out of the game's `config.set` requests.

## Connect and identify messages

Read the entire `type:"hello"` record first. It contains `protocol:"pyemuera.jsonl.2"`, a fresh `session` UUID string, initial `epoch:"1"`, `capabilities` (runtime method names), `required_host_capabilities`, `limits`, and the optional `image_backend` field. `image_backend` is `"GDI+"` or `"portable"` and reports the bitmap compositing route selected by the runtime: Windows selects GDI+ and other platforms select the portable raster path. It is a route indicator only; it does not confirm that the selected native library loaded or that bitmap operations passed a runtime test. Older v2 runtimes may omit it, so clients must tolerate its absence. An attach starts the game only after capability checks pass. Send the operations your host actually implements in `host_capabilities`. Put any runtime methods your client depends on in `required_capabilities`. Both are arrays of strings. A failed capability check leaves the session detached.

Before `client.attach`, a host may send `config.get` with `{"scope":"main","key":"AllowMultipleInstances"}`. The usual descriptor reports a single startup snapshot in both `active` and `persisted`. This read starts no game and takes no lock. Older v2 runtimes respond with `not_attached`. All other configuration operations still require attachment.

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

A fully opaque button-map pixel (alpha = 255) takes precedence over an overlapping HTML button. A positive pixel value selects the matching scene layer's `tooltip`. A value of 0 or a missing tooltip shows no hint. If the pixel is partially or fully transparent (alpha < 255), or the pointer is outside the map, show the node's `title` if present. The snapshot's `tooltip` object contains ERB overrides: `delay` and `duration` in milliseconds, and `foreground` and `background` as 24-bit RGB integers. Missing fields use host defaults. A zero duration uses the normal host tooltip lifetime. Cancel pending hints when the pointer leaves or its target disappears.

1. Collect `asset.created`, `asset.changed`, `asset.deleted` and `display.patch` events. Stage changes until `frame.present`. Presentation can occur during ordinary execution, on a forced redraw, at `AWAIT 0`, at input and at normal game end. Font and viewport requests can precede the first frame even under `REDRAW 0`.
2. On `frame.present`, use its `frame_id,snapshot_id,document_revision,layout_revision`. A small first frame may carry the whole viewport. A compact commit carries references and may include `scene`. A simple correct client always calls `display.snapshot` with the supplied `snapshot_id`. Continue answering host requests while assembling it.
3. Acquire missing asset generations for this frame, compose the viewport offscreen and show it atomically. Send `frame.ack {"frame_id":"…"}` once after presentation. Ack releases that frame's pins. Older unacknowledged snapshots remain readable. The current snapshot remains readable after ack until replaced. Service the last frame even if `session.ended` has arrived.
4. Retain caches keyed by session, epoch and identity/revision. A pending old frame can still reference an asset after a deletion event or slot reuse. Once its last pin is released, an obsolete generation can disappear. Missing a patch base calls for a snapshot of the committed frame.

`display.subscribe` takes `enabled` (boolean, initially true) and optional `scroll_y` (nonnegative integer pixels or null to follow the bottom). It returns `{enabled}`. Disabling patches still delivers frame commits. A patch with `operation:"patch"` names its `base_frame_id` (null on the first). For each of `nodes` and `rows`, delete the IDs in `remove`, replace/insert complete entries in `upsert` and, when non-null, apply the ID list in `order`. A replaced row contains its fragments. `operation:"snapshot"` directs the client to fetch the snapshot. Patches describe nodes and rows. Fetch the committed snapshot for complete viewport, scene and hit-region metadata.

When `client.attach.params.display_patch_view` is true, a patch also carries a `view` object with the committed viewport metadata, hit regions, tooltip options and frame identifiers. The scene is included when it changes and inherited from the base frame when omitted. The client must validate the base and commit IDs. If the patch is absent, does not match, or requests a snapshot, fetch the committed snapshot. The default leaves the existing event format unchanged.

The GUI can opt into lossless dynamic image updates by adding `asset.delta` to `host_capabilities` with `asset_scope="viewport"` and `display_patch_view=true`. A `display.patch` event may then include `asset_deltas`, keyed by dynamic asset ID. Each entry identifies `base_revision` and `asset_revision` in the current epoch. For the same dimensions and straight RGBA8 format, replace the ordered, non-overlapping `spans` (byte offset and byte count, multiples of four) with successive bytes of the Base64-decoded `data`. With `solid=true`, the spans must be empty and `data` decodes to one RGBA8 pixel repeated across the whole image. Otherwise empty spans preserve pixels while advancing the revision. Check the unsigned `crc32` of the entire reconstructed image. Up to 16 images and 64 KiB of raw replacements can be sent per patch.

Only use a delta after validating the frame patch and both revisions. If the base is missing, the delta is absent or validation fails, read the full new revision via `asset.read`. Keep earlier frames immutable. Acknowledge the frame only after all assets have been assembled and drawn.
The optional host capability `asset.zlib` applies only to `asset.read`. Without it, the runtime sends `base64`. With it, the runtime chooses `base64` or `zlib+base64` independently for each chunk. For `zlib+base64`, decode Base64 and inflate a single zlib stream. All offsets, lengths and budgets refer to uncompressed bytes. Bound output to the requested range and require exactly `length` bytes. Reject unknown encodings, truncated streams and trailing data. Never display or acknowledge an incomplete frame.


A snapshot has `width,height,content_height,scroll_y,background,history_first,nodes,rows,hit_regions,scene` and the commit identifiers. It contains intersecting viewport rows. Coordinates in rows and hit regions are document pixels; subtract `scroll_y` when painting. Rows carry `row_id,logical_line_id,y,height,alignment,pending,fragments`. Each fragment identifies `node_id,start,end,x,y,width,height`. Slice node text by Unicode code points with exclusive `end`; JavaScript clients must account for UTF-16 surrogate pairs. Use supplied geometry and clipping. The runtime has already measured and wrapped the text.

An optional `explicit_color: true` on text or buttons preserves an explicit HTML color when viewing scrollback. Otherwise, only text matching the default foreground uses the log color. The focus color takes precedence on a highlighted button.

Nodes carry `node_id,node_revision,logical_line_id,type,text,style`. Style includes family, pixel size, color, focus color and font attributes. Preserve button `button_id,value_type,value,title` when present, including on a visual element. Text, buttons, image sprites and shapes may share a row. Images can specify normal and selected graphics (`src,srcb,selected`), crop and signed geometry. `scene` contains asset descriptors, named sprites, ordered layers, a button map and `animation_timer_ms`. Layers carry position, depth, normal/selected graphics, button and tooltip. Respect bottom-relative layer positions. For animated sprites use the committed `current_frame` index into `frames`, each with an asset reference, crop, position and `duration_ms`. A null index has no current image. The runtime issues timer presentations during eligible untimed input; timed input and ordinary execution do not grant a free-running repaint timer.

## Read snapshots, history and resources

`client.attach.params.asset_scope` selects which images appear in `scene.assets` for the session, including after reload. The default `"all"` enumerates every live graphics slot. The bundled GUI requests `"viewport"` to publish the background layers, button map, and images in visible document rows, including selected sprites and animation frames. Scrolling or changing screens can remove and later republish an image. A game can still read and draw its off-screen bitmaps. A negotiated `image.draw` request provides readable descriptors for both operands.

Both scopes use the 134,217,728-byte RGBA8 budget. Repeated references to one asset generation share its bytes. Unacknowledged frames pin the exact generations they name. Ack the frame after painting to release those pins. If the required generations alone exceed the budget, presentation fails with `E_ASSET_LIMIT`. Start new asset and frame caches for each epoch.

| Method | Request parameters | Result |
| --- | --- | --- |
| `display.snapshot` | Optional `snapshot_id` (alias `frame_id`), otherwise current. Optional `offset,length`. | The viewport object for a small default read, otherwise a chunk of its serialized JSON. |
| `display.history` | Same identity, `cursor` as a decimal string (omit to start), `limit` as 1–100 rows (default 100). Supply `offset` to request chunks. | `snapshot_id,first_cursor,next_cursor,has_more,lines,current`. `lines` are completed log rows; `current` is the open log buffer. |
| `asset.describe` | `asset_id` and optional `asset_revision` (omit for latest). | `asset_id,asset_revision,width,height,format,source_format,stride,alpha,total_bytes,updated_rect`. File resources may include `source_sha256`. |
| `asset.read` | `asset_id,asset_revision,offset,length`. | Same asset identity, `offset,length,total_bytes,encoding,data`. `length` is the number of uncompressed bytes returned. |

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

### Transfers in the bundled GUI

The Windows drawing path can use a BGRA buffer directly. Pixel data on the wire uses RGBA8. When applying `display.patch`, the client checks resource identity and generation before reusing a cached image. The per-frame image budget is 128 MiB. For images of known size, the client issues up to four concurrent `asset.read` requests in chunks of 192 KiB.

The client sends `frame.ack` after drawing. If image transfer fails, it withholds the ACK for the incomplete frame, clears the display and queued frames, releases image resources and stops the session.

## Host services and input

Reply to `host.request` using `host.reply` with `request_id` and exactly one of `result,error,upload`. At most one host operation is active. `host.update` pushes viewport changes; initially both dimensions are required. Subsequent updates can be partial. Send `font_changed:true` after a font change. DPI changes also invalidate measurements. Focus transitions clear cached key state.

| Host operation | Request → host result |
| --- | --- |
| `viewport` (required) | `{}` → `{width,height,dpi,focused}`. Use drawable client pixels, integer dimensions 1–65535, finite positive DPI ≤ 9600 and a boolean focus flag. |
| `font.measure` (required) | `{text,style}` → `{width,height,ascent,descent}` in pixels. Measure the whole string with the requested face, size and attributes. Layout consumes nonnegative integer `width`. |
| `pointer.position` | `{}` → `{x,y}`, current position relative to the viewport's top-left, including outside it. |
| `key.state` | `{keycode}` → `{state}`, signed 16-bit Win32 key state including pressed/toggle bits. |
| `input.edit` | `{text}` → `{text}` after the entry actually contains that exact string. The runtime emits `input.changed` with `text,input_id` (ID can be null). |

A focused host can include `keyboard_state` in the viewport result or a `host.update` to initialize the keyboard state. It supplies a fresh snapshot with each `input.key`. Use 512 hexadecimal digits for 256 bytes in VK order. Bit 7 denotes a pressed key and bit 0 denotes a toggled key. The runtime reads the queued state at Emuera's input dispatch points, including the start of `AWAIT` and the end of an input wait. A key event that arrives during the sleep in `AWAIT` becomes visible at a subsequent dispatch point. Hosts that omit the snapshot can use the individual `key.state` operation and the `state` field.

`input.requested` publishes `input_id,kind,default`. Use the token from the live wait. A new frame during the wait can keep the same input ID. `input.accepted` consumes it immediately; `input.expired` closes it on timeout. `get_state` returns `phase,input,error,frame_id` and is available before attach. Phases include `detached,starting,running,input,exited,error`. The runtime owns deadlines.

| Method | Parameters and behavior |
| --- | --- |
| `input.submit` | `{"input_id":"1","value":{"type":"integer","value":"7"}}`. Integer input uses signed Int64 decimal **strings**. Use `type:"string"` for string and wait input. Keep strings verbatim. Submit `""` with the expected type for empty Enter; a defaultless integer rejects it. Kinds include `integer,string,one_integer,one_string`, their `timed_` variants, `wait,key_wait,timed_wait` and `mousekey`. Use primitive events for `mousekey`. Optional boolean `message_skip` defaults to false. True starts message skipping with this value, until a value input or a forced stop. The runtime does not expand macro text. |
| `input.edit` | `{input_id,text}` edits the current field through the host. The wait remains active. |
| `input.key` | `{keycode,down,state?,keyboard_state?,keydata?,input_id?}`. `keycode` is VK 0–255, `down` a boolean, optional `state` a signed 16-bit sample, `keydata` the nonnegative WinForms code with modifiers. Omitting `input_id` updates state only. With a current wait, key-up only updates state. Key-down can finish a key wait or a primitive mouse/key wait. |
| `input.pointer` | `{input_id,frame_id,layout_revision,x,y,action,button?,delta?,scroll_y?}`. Send coordinates in viewport pixels, top-left origin, with the **presented** frame and revision. `down` buttons 1–5 correspond to left/middle/right/X1/X2. `wheel` uses signed `delta`. At a string input wait, a left click on a numeric button submits its decimal text (e.g. `[ 34]` gives `RESULTS == "34"`). A string button keeps its original text. At an integer wait, a numeric button supplies its integer value. A hit on an image button map leaves ordinary input active. |

Check `result.accepted` on submit/key/pointer responses. A handled state update can return false. In `INPUTMOUSEKEY` the runtime writes `RESULT:0..4` for button-down as `(1,buttonFlag,x,y-height,mapID)`, wheel as `(2,delta,x,y-height,0)`, key-down as `(3,VK,KeyData,0,0)`, and timeout as `(4,0,0,0,0)`. Missing map ID is −1. Send host coordinates without pre-converting Y.

## Variables, configuration and application controls

`get_variable {"name":"RESULT:0"}` returns `result.variable` with `name,type,value`. Indices must be literals. `get_range {"name":"A","offset":0,"count":4}` reads a supported one-dimensional array (up to 100 entries) into `result.range` with `name,type,dimensions,offset,count,values`. Both preserve integer values as decimal strings.

| Method | Parameters and result |
| --- | --- |
| `config.describe` / `config.get` | `scope` defaults to `main`; `debug` requires debug mode. Describe without a key returns `{scope,items}`. Supply `key` for one descriptor with `key,label,type,default,active,persisted,fixed,scope,file,apply,inventory_id`, plus applicable `choices` or `min,max`. |
| `config.set` | Set one `key,value` or send a `values` object for a batch, with optional `scope,save_mode`. See the request, types and error handling below. |
| `app.state` / `app.actions` | `{}` → application metadata (`title,caption,engine,version,debug,menu_visible`) or `{actions}`. Each action descriptor has `action,enabled,params,inventory_id`. Title changes emit `app.state`. |
| `app.invoke` | `{action,...}`. `reboot,title,exit,reload_all`; `reload_files` with `paths` (1–256 ERB files); `reload_folder` with `directory`; `output_log` with optional `path` (default `emuera.log`); `system_command` with `command` and preferably the current `input_id`. Use game-relative paths. An optional `confirmed:false` cancels. `app.result` carries `action,result` on execution. |
| `debug.describe` | `{}` → debug state and `operations` with per-action availability and parameter names. |
| `debug.inspect` | `kind` is `state,trace,console,watch`. Trace returns `frames` with function, file and line. Console returns `lines,current`. Watch evaluates the requested `expressions` in order and returns a typed value or error for each row. Each refresh evaluates them again, including any increments or ERB function side effects. |
| `debug.invoke` | `open,close,clear,watch_load,watch_save` take `action`. `watch_set` also takes `expressions`, `topmost` takes boolean `value`, and `command` takes `erb_text` at an open debug input wait. Enter an ERB expression, assignment or permitted instruction such as `VARSET`. A successful instruction returns its name, e.g. `{"executed":"VARSET"}`. Input waits, flow control and other instructions prohibited in the v24 debugger are rejected before their arguments run. Monitor `debug.state` and `debug.output` for state and results. |

When your frontend opens a menu, check which actions are available with `app.actions`. A reboot or return to title responds in the old epoch, then publishes `state.changed` in the new one. Drop old waits, frame/asset/patch caches and host callbacks. Successful reload enters a temporary `key_wait` in a new epoch, then restores the original wait with a fresh `input_id`. A failed reload preflight leaves the original wait active. `app.invoke exit` ends game execution. The source edition exercises these transitions in `tests/host_probe_controls_process.py`.

In the bundled GUI, **File → Exit** asks for confirmation. Cancel sends no exit request. The main window’s close button closes it immediately. The GUI uses `menu_visible` from `app.state` to show or hide the menu bar and `debug` to control the Debug menu.

**PyEmuera → Restart in CLI…** is a frontend action. The `reboot` action of `app.invoke` restarts within the same service. To switch to the CLI, the GUI asks for confirmation, checks the launch environment, verifies the current input prompt with `get_state` and sends `shutdown`. Only after the runtime exits cleanly does the GUI start a separate process with `--cli`. No live VM state is transferred.

### Map frontend actions to a pipe

| Player action | Frontend work | Request |
| --- | --- | --- |
| Copy part of the log | Show the returned lines, collect the selection and write it to the OS clipboard. | Page through `display.history` on the game pipe. To save a game log to a file, use `app.invoke` with `action:"output_log"`. |
| Pick a font, color or configuration preset | Stage edits locally, discard them on Cancel and collect changed keys on Save. | Read `config.describe` and send `config.set` on Save. |
| Translate a displayed sentence | Resolve the clicked canvas item to its current node, accept matching overlays and draw them. | Send `observe` and `submit` to the translation child. Send the player's game input on the game pipe with its original typed value and current input ID. |

### Save a configuration dialog

Use `config.describe` to retrieve the 64 main settings (`scope:"main"`) or the seven debug settings (`scope:"debug"`). The bundled GUI uses eight tabs for the main settings and a separate debug dialog. Display localized captions and send the descriptor's exact, case-sensitive `key` (for example, `useLanguage`). The GUI submits only edited keys in a nonempty `values` object. Each line below is a separate request. Substitute the current session and epoch.

```jsonl
{"protocol":"pyemuera.jsonl.2","session":"SESSION","epoch":"1","id":"settings","method":"config.describe","params":{"scope":"main"}}
{"protocol":"pyemuera.jsonl.2","session":"SESSION","epoch":"1","id":"save-size","method":"config.set","params":{"scope":"main","values":{"WindowX":800,"WindowY":600},"save_mode":"save"}}
```

With the default window size, the two descriptors in `result.items` report `WindowX` with `active:760, saved:800, persisted:800` and `WindowY` with `active:480, saved:600, persisted:600`. The batch result has the shape `{scope,items}` even for one entry. The single-setting form, for example `{"key":"FontSize","value":20}` in `params`, returns the descriptor directly. `config.changed.setting` carries the corresponding save result. Validation of the entire batch precedes file replacement.

Use one scope per request. For example, a debug-mode child accepts `{"scope":"debug","values":{"DebugWindowTopMost":false},"save_mode":"save"}` as `params`. When `values` is present the runtime uses that map. A file-only key such as `SkipFrame` is outside the dialog's public key set. With no edited values, the GUI closes the dialog on Save and uses `app.invoke {"action":"reboot"}` for a requested reboot.

| Descriptor type | JSON value accepted by `config.set` |
| --- | --- |
| `bool` | `true` or `false`, e.g. `"UseMouse":true`. |
| `int` | JSON integer within the inclusive `min` and `max` in the descriptor. For `WindowX` at its default these are 128 and 5000. |
| `Color` | Three integers in R, G, B order, each 0–255, e.g. `"BackColor":[16,32,48]`. |
| Enum type, e.g. `TextDrawingMode` | One exact string from `choices`, e.g. `"TextDrawingMode":"GRAPHICS"`. |
| `string` | At most 4096 characters, excluding NUL, CR and LF. Supply a nonempty trimmed value except for `EditorArgument`, which allows empty or surrounding whitespace. Only `TextEditor` accepts a colon, with a backslash following the first colon (JSON example `"TextEditor":"C:\\Tools\\editor.exe"`). |

`scope:"main"` (the default) persists to the game's `emuera.config`. With `save`, `active` is the running VM's value and `persisted` is the value read back after writing. On main scope, `save_mode:"save_reboot"` (alias `"reboot"`) also requests a reboot. Read `result.transition.next_epoch`, then refresh descriptors after `state.changed`. `scope:"debug"` requires `--debug`, writes `debug/debug.config` and supports `save` only. Its descriptors advertise `apply:"next_config_load"`. The debugger window's immediate `topmost` action is separate from the saved startup default.

Handle errors by `error.code`. Use `unknown_config_key` to refresh the key list for that scope (also returned for an empty or non-object `values`), `invalid_scope` for an unknown scope and `debug_disabled` for debug settings in normal play. A fixed descriptor yields `config_fixed`. A value of the wrong type, range or choice yields `invalid_config_value`, e.g. `"WindowY":false` rejects the entire size request above. An unsupported save mode yields `invalid_params`. For `action_unavailable`, check reboot availability. For `config_encoding` or `control_io`, check the file encoding or access and read back the settings.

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

## Diagnostic decisions, notifications and editor

Include `"confirm"` in `client.attach.params.host_capabilities` to receive interactive warnings. A `host.request` with `operation:"confirm"` supplies the original `caption,message`, `choices:["yes","no"]` and a `kind`. Display the question and continue reading the pipe. Match the session, epoch and request ID when sending the answer. For example, to continue past request `7` in epoch `1`, send:

```jsonl
{"protocol":"pyemuera.jsonl.2","session":"SESSION","epoch":"1","id":"answer-7","method":"host.reply","params":{"request_id":"7","result":{"answer":"no"}}}
```

| `kind` | Additional fields | `yes` | `no` |
| --- | --- | --- | --- |
| `config`, `replace` | `details` contains loader warnings in file order | Stop initialization with `E_INITIALIZATION_STOPPED` | Continue using the values accepted by the loader |
| `infinite_loop` | `file,line,lines,elapsed_ms` | Terminate with `E_INFINITE_LOOP` at that source line | Reset the line count and clock, then resume |

Human decisions stay pending until answered or disconnected. A malformed answer returns `invalid_params` and can be corrected. A consumed request returns `stale_host_request`. Shutdown also interrupts a pending decision. Hosts omitting `confirm` retain unattended startup and execution. A positive `InfiniteLoopAlertTime` is checked every 10,000 VM instructions. The explicit `--max-steps` budget still applies.

An execution failure emits `diagnostic` with `severity:"error"` before `session.ended` signals `game_error`. Display the original `diagnostic_message` when present, otherwise `message`. Show the optional `file,line`. Use `sound:"hand"` for the system error sound. A user's decision to stop initialization carries `sound:null`. An unexpected EOF during gameplay can leave the frontend as the only component able to report loss of the runtime.

When the user selects the current diagnostic source, send the following request. Check for `diagnostic.editor` in hello first.

```jsonl
{"protocol":"pyemuera.jsonl.2","session":"SESSION","epoch":"1","id":"source","method":"diagnostic.editor","params":{}}
```

The result supplies the resolved local `file`, one-based `line`, and the active native `TextEditor,EditorType,EditorArgument` settings. A missing source or position returns `no_source`. The frontend launches the editor. For line 73, append `-Y=73` for SAKURA, `/jl=73` for TERAPAD, or the two arguments `/l`, `73` for EMEDITOR. For USER_SETTING, concatenate the configured prefix and the decimal line number before splitting arguments, preserving significant spaces. An empty prefix supplies only the file. In all cases pass the path as one final argument. The bundled GUI shows the executable and arguments for confirmation, starts the process without a shell and reports launch failures with the error sound and a localized message.

For an analysis session, start the child with `python PyEmuera.pyz --jsonl-api --jsonl-version 2 --analysis-root GAME --analysis GAME/ERB` and attach normally. After writing `GAME/Analysis.log` the runtime sends `diagnostic` with `code:"I_ANALYSIS_COMPLETE",severity:"info",sound:"asterisk"`, followed by `session.ended` with `phase:"exited",reason:"analysis_complete"`. Play the system information sound and display the message. To display analysis results in the GUI, run `python -m tools.reference_gui GAME --analysis GAME/ERB` from a checkout or extracted runtime ZIP. The standalone `--gui` option cannot be combined with `--analysis`.

To open a caller from the fatal event's `stack`, send `diagnostic.editor` with that entry's `file,line`, for example `{"file":"ERB/MAIN.ERB","line":2}`. Analysis also emits positioned `diagnostic` events with `severity:"warning"` before the completion notice. Retain each reported location and send the same two fields when the user selects it. This includes explicitly analyzed ERB files outside the game directory. The runtime returns `no_source` for an unreported location. Clear saved positions when the epoch changes.

## Source edition references

Paths below are relative to the source checkout or extracted source ZIP.

| Contract | Implementation or executable example |
| --- | --- |
| GUI startup, child processes and switching to the CLI | `pyemuera/launch.py`, `tools/reference_gui/__main__.py`, `tools/reference_gui/wire.py`, `tools/reference_gui/cli_switch.py` |
| Handshake, interleaving, waits and end-of-game acknowledgements | `pyemuera/jsonl_v2.py`, `tests/test_jsonl_v2_process.py` |
| UTF-8 framing, limits and shutdown | `pyemuera/jsonl_v2_transport.py` |
| Snapshot, patch, history and chunk assembly | `pyemuera/jsonl_v2_frames.py`, `tools/reference_gui/chunks.py` |
| Pixel layout, host measurement and primitive input | `pyemuera/v2_display.py`, `pyemuera/jsonl_v2_input.py`, `tools/reference_gui/tk_host.py` |
| Image generations and uploads | `pyemuera/v2_assets.py`, `tests/test_graphics_v2_process.py` |
| Application, configuration and debug actions | `pyemuera/v2_controls.py`, `pyemuera/v2_debug.py`, `tests/host_probe_controls_process.py` |

## Language hint for fonts

Hosts may advertise `font.language`. Only then does the runtime add the game's East Asian language setting (default `JAPANESE`) to `style.language` on display nodes. Use this hint to find a fallback when the requested face is missing. Interface and translation languages are independent. Older clients need no changes.
