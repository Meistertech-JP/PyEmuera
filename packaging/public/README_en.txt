PyEmuera 3.2.0 (Pamyura)
==============================================================

PyEmuera runs Emuera variants (ERB, ERH and CSV) in a terminal or GUI.
It is an independent Python runtime based on Emuera1824+v24 behavior.
Use it to play games, develop variants, replay inputs and connect tools.

QUICK START

  Install Python 3.10 or later and extract PyEmuera-3.2.0-runtime.zip.
  On Windows, drag a variant folder containing ERB and CSV onto
  Start_PyEmuera.bat. To start from a terminal, run:

      python PyEmuera.pyz "variant-folder"

  Use python3 if needed. To play in a window, use a Python build with
  Tcl/Tk and run this command from the extracted runtime directory:

      python -m tools.reference_gui "variant-folder" --engine PyEmuera.pyz

  The reference GUI displays images and sprites and supports buttons
  and mouse input. Audio playback is unsupported. 日本語版は README_ja.txt です。

BUNDLED GAMES

  ZORKERB r30 includes ERB ports of Zork I and II. Double-click
  ZORKERB-I.bat or ZORKERB-II.bat on Windows. From the extracted
  runtime directory you can also select the game by folder:

      python PyEmuera.pyz ZORKERB-I
      python PyEmuera.pyz ZORKERB-II

  Enter 0 at the title screen to start a new game. In-game commands
  are in English. For licenses and sources, see zorkerb/LICENSE,
  zorkerb/THIRD_PARTY_NOTICES.md, zorkerb/licenses/ and zorkerb/docs/SOURCES.md.
  Upstream release: https://github.com/Meistertech-JP/ZORKERB/releases/tag/r30

  The guides under zorkerb/ describe the standalone r30 release.
  Use the commands above for PyEmuera 3.2.0. The checksum file
  zorkerb/SHA256SUMS.txt describes the original r30 bundle, including
  its PyEmuera-3.0.0.pyz and its original launchers. To verify this
  runtime ZIP's contents, use SHA256SUMS.txt at the extracted root.

  To replay the bundled Pamyura Walkbook sample:

      python PyEmuera.pyz sample --inputs sample/replay.txt --no-wait

PYPY

  PyPy implementing Python 3.10 or later can also run PyEmuera.
  Speed depends on the game and host. In a historical PyEmuera 3.1.0
  full-length, time-synchronized BadAppleERB v1.0.0 run, PyPy 8.0.1 averaged 29.4 fps
  and CPython 3.12.10 averaged 5.9 fps on Windows 10 (80×25 ConPTY).

      pypy3 PyEmuera.pyz "variant-folder"

SMARTPHONE TERMINALS

  Use the same pyz as on a PC with a Python 3.10 or later terminal app.
  Run the python or python3 command under Quick Start. The app needs
  access to the variant files and permission to write saves.

TRANSLATION AND EXTERNAL CLIENTS

  On first launch, choose PyEmuera → 表示言語 → English.
  For translation, open Translation → Translation settings… and select DeepL Free
  or Pro, OpenAI, LM Studio (PLaMo Translate or another model), or another
  OpenAI-compatible API. Choose the languages and test the connection. With
  PLaMo, select the preset for your model, then choose a listed model or enter
  its ID. Enabling translation sends eligible visible text to the endpoint.
  The game receives the original input and button values.

  Use an existing key or enter a masked key just for this session. On Windows,
  saving a key stores it in the current user's environment. The GUI asks before
  replacing an existing value. Other programs running as that user can read it.
  For an endpoint of your own, configure a separate key. See docs/gui-jsonl.md
  for connection setup, profile import/export and preference locations.

  --jsonl-api defaults to v1 for game state, choices, variables and
  input. A rendering and mouse-input host uses --jsonl-api --jsonl-version 2.
  To run just the translation service with a local server and model:

      python PyEmuera.pyz --translation-jsonl --profile examples/translation/local-plamo3.json

  See docs/gui-jsonl.md for setup, docs/gui-protocol.md for v2 and
  docs/translation-jsonl.md for the translation protocol. The source ZIP
  contains the v1 specification at docs/jsonl-api.md.

CHANGES IN 3.1.0

  Version 3.1.0 introduced compatibility fixes for saving and loading,
  changes to initialization, expression evaluation and loops, and a
  JSONL API for reading state, choices and variables and sending input.
  The 3.1.0 terminal runtime also supported some internal bitmap
  and sprite operations.

SAVES AND GUI FILES

  Inside the variant folder, new saves go under .pyemuera/. Saving GUI
  settings writes emuera.config (main) or debug/debug.config (debug).
  They take effect at the next settings load.
  Save and reboot applies the main settings immediately by restarting
  the game. Changed key macros go to macro.txt on GUI reboot or exit.
  With --debug, saving the watch list writes debug/watchlist.csv.
  Closing the debugger saves the watch list and debug/console.log. A game
  reboot or exit from the menu also closes an open debugger.
  The GUI's log export writes the chosen .log file inside the variant
  (default emuera.log). The GUI's --record option takes a new file path,
  relative to the working directory or absolute.
  On Windows, Check_PyEmuera.bat checks whether a variant can load and
  Diagnose_PyEmuera.bat starts it with diagnostic logging. Both write
  to reports/ beside the batch files. For details
  see HOW_TO_USE_ja.txt, KNOWN_ISSUES_ja.txt and CHANGELOG_ja.txt (Japanese).

  Source and tests are distributed in PyEmuera-3.2.0-source.zip. Its
  README_en.md includes the gameplay and ERB wireframe WebP demos in docs/images/.
  https://github.com/Meistertech-JP/PyEmuera

  PyEmuera is licensed under the MIT License (LICENSE.txt).
  See THIRD_PARTY_NOTICES.txt for third-party terms.
