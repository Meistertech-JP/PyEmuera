PyEmuera 3.2.0 (Pamyura)
==============================================================

PyEmuera runs Emuera variants (ERB, ERH and CSV) in a terminal or GUI.
It is an independent Python runtime based on Emuera1824+v24 behavior.
Use it to play games, develop variants, replay inputs and connect tools.

FIRST GAME ON WINDOWS

  1. Install Python 3.10 or later from https://www.python.org/downloads/windows/
  2. Right-click PyEmuera-3.2.0-runtime.zip and select Extract All.
  3. Copy PyEmuera.pyz into your game folder and double-click it.

      Game folder
        + ERB/
        + CSV/
        + emuera.config  (if present)
        + Emuera.exe     (you can keep it)
        + PyEmuera.pyz   <- copy here

  If Windows asks which app to use, choose Python. If the file does not open
  or you prefer to keep it separate, drag the game folder onto Start_PyEmuera.bat
  in the extracted runtime. 日本語版は README_ja.txt です。

PLAY IN A WINDOW

  Copy PyEmuera.pyz and the complete tools and examples folders from the
  runtime into the game folder. The examples folder contains translation
  profiles. In the game folder, Shift-right-click an empty area to open
  PowerShell, or type cmd in the Explorer address bar and press Enter. Run

      python -m tools.reference_gui . --engine PyEmuera.pyz

  The dot means the current game folder. The GUI requires Tcl/Tk and a
  graphical display. Run python -m tkinter to check that a window opens.
  If the game already has folders with those names, keep the runtime separate.
  Run either command below from the extracted runtime and replace
  variant-folder with the path to the game. The first command starts text
  mode and the second opens the GUI. Use python3 on Linux if needed.

      python PyEmuera.pyz "variant-folder"
      python -m tools.reference_gui "variant-folder" --engine PyEmuera.pyz

  Choose PyEmuera → 表示言語 → English, then Translation → Translation settings…
  to select a provider and languages. Back up your game before saving settings.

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

  To try the text version, use a Python 3.10 or later terminal app with
  access to game files and permission to write saves. We have not tested
  this environment with 3.2.0.

TRANSLATION AND EXTERNAL CLIENTS

  For translation, open Translation → Translation settings… and select DeepL Free
  or Pro, OpenAI, LM Studio (PLaMo Translate or another model), or another
  OpenAI-compatible API. Choose the languages and test the connection. With
  PLaMo, select the preset for your model, then choose a listed model or enter
  its ID. Enabling translation sends eligible visible text to the endpoint.
  The game receives the original input and button values.

  Translation runs automatically when enabled. Right-click text to translate
  a line. Use Shift + right-click during message waits. INPUTMOUSEKEY gives
  the game priority over translation. Ordinary play works offline. Remote
  translation needs an internet connection and may send names shown in-game.

  Use an existing key or enter a masked key just for this session. On Windows,
  saving a key stores it in the current user's environment. On Linux it goes
  into a user-only plain-text file in the settings folder. The GUI asks before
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

CHANGES IN 3.2.0

  The reference GUI displays backgrounds, sprites and animation and accepts
  keyboard and mouse input. The terminal displays text. Audio is unsupported.
  This release also fixes input history, save handling, evaluation order and
  syntax diagnostics. The formal regression suite ran under CPython on
  Windows 10 and Linux. During development, selected game routes covering
  image display and the return from battle ran under CPython and PyPy on
  both systems. See docs/gui-jsonl.md for graphics support and limitations.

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
