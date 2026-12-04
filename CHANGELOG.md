# Changelog

[日本語](CHANGELOG_ja.md)

## 3.2.0

- Set up translation endpoints, models, languages and credentials in the Japanese or English reference GUI. PLaMo Translate presets select the model-specific prompt format.
- Added JSONL v2 and a Tk client that receives frames, displays images and buttons, and sends input to the running game.
- The client can translate displayed text while preserving the original button values, player input and text read by ERB. [GUI and translation setup](docs/gui-jsonl.md)

## 3.1.0

- Improved expression, array and reference handling, control flow, input, and diagnostics using Emuera1824+v24 observations. Updated SAVE/LOAD behavior and regression coverage.
- Added off-screen bitmap and sprite handling for supported operations. Terminal output remains text.
- Added a JSON Lines interface for inspecting the live game and submitting input.
- Updated the runtime bundle to ZORKERB r30, including both games and their launchers.
- Reduced work during initialization, expression evaluation and loops. Performance and input responsiveness vary with the route.

See the [feature overview](docs/features.md), [compatibility details](COMPATIBILITY_ja.md) and [API reference](docs/jsonl-api.md).

## Earlier releases

See the [3.0.0 release and previous versions](https://github.com/Meistertech-JP/PyEmuera/releases).
