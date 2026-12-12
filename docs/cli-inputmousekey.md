# INPUTMOUSEKEY on the PyEmuera 3.5.0 CLI

`INPUTMOUSEKEY` accepts an optional integer expression. PyEmuera evaluates it before checking whether the requested wait is available. The default is zero. Following Emuera1824+v24, a positive value is narrowed to a signed 32-bit integer.

- A positive deadline after narrowing runs the timeout path, in milliseconds. On timeout the command sets `RESULT:0` through `RESULT:4` to `4, 0, 0, 0, 0`. The wait is non-skippable during `SKIPDISP`. Terminal input cannot end it early.
- An omitted or nonpositive deadline after narrowing would require GUI mouse or raw-key input. The CLI reports `E_UNSUPPORTED` before changing the input result variables.
- A deadline above 24 hours after narrowing reports `E_LIMIT`.

The [GUI](gui-jsonl.md) supports raw key and mouse events through JSONL v2. During an `INPUTMOUSEKEY` wait the game takes priority over manual translation, and **Restart in CLI…** is unavailable.

The [feature overview](features.md) describes other terminal input modes.
