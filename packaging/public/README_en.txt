PyEmuera 3.6.0 (Pamyura)
==============================================================

PyEmuera is an independent Python engine for Emuera games (variants).
PyEmuera targets compatibility with Emuera 1.824+v24. Extensions specific to EE and EM are outside its scope.
日本語版は README_ja.txt です。

In 3.6.0, a missing font can be replaced with a font for the game's language.
For Japanese punctuation on Linux, check for a Japanese face such as Noto Sans CJK JP.
Open PyEmuera > Environment report to inspect the selected face. From a terminal,
use python PyEmuera.pyz --diagnose for a report without opening a window.

We tested the GUI on Windows 10 and Alpine Linux under QEMU. The release suite
covers 4,461 tests. All applicable tests passed on both systems.

Use Save format (next launch) to set the format for one game. Changing this option
does not move or convert saves. JSON (the default) uses .pyemuera/saves. Emuera text
and binary share .pyemuera/native-saves and can overwrite the same slot. Test any
transfer on a copy first. User-defined SAVEDATA CHARADATA requires binary saves.
Line breaks in SAVESTR can shift elements when loading a text save.

Variable and array reads take fewer steps. If you disconnect a monitor,
PyEmuera can bring an off-screen game or debug window back into view.

FIRST GAME ON WINDOWS

  1. Install Python 3.10 or later with Tcl/Tk. Run python -m tkinter
     in Command Prompt and check that a small window opens.
     https://www.python.org/downloads/windows/
  2. Right-click PyEmuera-3.6.0-runtime.zip and choose Extract All.
     Try a copy of your game first. PyEmuera and Emuera share some
     settings and macro files.
  3. Copy just PyEmuera.pyz into the game folder. It includes the GUI
     and translation profile templates. You can leave the tools and
     examples folders in the extracted runtime.

      Game folder
        + ERB/
        + CSV/
        + emuera.config  (if present)
        + Emuera.exe     (you can keep it)
        + PyEmuera.pyz   <- copy here

  4. If .pyz files are associated with a Python installation that has
     working Tk support, double-click PyEmuera.pyz to open the GUI.
     Without a file association, run this in the game folder.

      python PyEmuera.pyz

  To play without copying anything into the game folder, double-click
  Start_PyEmuera.bat in the extracted runtime with no arguments and
  select the game folder. Dragging a game folder onto Start_PyEmuera.bat
  still launches the terminal (CLI). Use the GUI for images or mouse input.

CHOOSING THE GUI OR CLI

  In the extracted runtime, replace variant-folder with the game path.
  The first line opens the GUI. The second starts the CLI. Passing only
  the path as in the third line still starts the CLI.

      python PyEmuera.pyz --gui "variant-folder"
      python PyEmuera.pyz --cli "variant-folder"
      python PyEmuera.pyz "variant-folder"

  The GUI is the default for interactive launches without arguments.
  It looks for ERB beside the pyz, then in the working directory. If
  neither contains ERB, you can choose a folder. If Tk or a display is
  unavailable, a launch without arguments falls back to the CLI. An
  explicit --gui launch exits with an error in that case.
  Redirecting standard input or output selects the CLI on a no-argument
  launch and rules out --gui. The CLI works without Tk.

  At a normal input prompt, choose PyEmuera → Restart in CLI… to start
  the game over in a terminal. Save in the game first. Restarting does
  not save automatically. Unsaved progress will be lost. Cancel is the
  default. The GUI explains when a switch is unavailable. Even after a
  successful switch, later scenes may require mouse input or other GUI
  features. To return, exit the CLI and start the same game with --gui.

DISPLAY LANGUAGE AND GAME SETTINGS

  The GUI starts in Japanese on first use. To switch to English, choose
  PyEmuera → 表示言語 → English. This leaves the original game text and
  the source and target languages for translation unchanged.

  Help → Settings groups 64 settings into eight tabs. A game can lock
  some settings. Save applies changes on the next launch. Choose Save and
  restart to apply them now. Cancel discards your edits. For the seven
  debugger settings, start with --gui --debug, press Ctrl+D and choose
  Configuration → Configure… in the debug window.

BUNDLED GAMES

  ZORKERB r30 includes ERB ports of Zork I and II. Double-click
  ZORKERB-I.bat or ZORKERB-II.bat on Windows. From the extracted
  runtime directory you can also select the game by folder.

      python PyEmuera.pyz ZORKERB-I
      python PyEmuera.pyz ZORKERB-II

  Enter 0 at the title screen to start a new game. In-game commands
  are in English. For licenses and sources, see zorkerb/LICENSE,
  zorkerb/THIRD_PARTY_NOTICES.md, zorkerb/licenses/ and zorkerb/docs/SOURCES.md.
  See https://github.com/Meistertech-JP/ZORKERB/releases/tag/r30 for the original release.

  The guides under zorkerb/ describe the standalone r30 release.
  Use the commands above for PyEmuera 3.6.0. The checksum file
  zorkerb/SHA256SUMS.txt describes the original r30 bundle, including
  its PyEmuera-3.0.0.pyz and its original launchers. To verify this
  runtime ZIP's contents, use SHA256SUMS.txt at the extracted root.

  For the Pamyura Walkbook sample, the first command opens the GUI.
  The second replays the example inputs in the CLI.

      python PyEmuera.pyz --gui sample
      python PyEmuera.pyz sample --inputs sample/replay.txt --no-wait

LINUX, PYPY AND SMARTPHONES

  On Linux, use python3 if needed. For the GUI, you need a display and
  matching versions of tkinter and Tcl/Tk for that interpreter. Install
  any missing components with your system package manager, then run
  python3 -m tkinter. For PyPy implementing Python 3.10 or later, check
  its own Tk installation with pypy3 -m tkinter.

      pypy3 PyEmuera.pyz "variant-folder"

  To try the CLI on a smartphone, use a Python 3.10 or later terminal app
  with access to the game files and permission to write saves. Smartphone
  terminals are untested with 3.6.0.

TRANSLATION

  Ordinary play works offline. Open Translation → Translation settings…
  to choose DeepL Free or Pro, OpenAI, LM Studio (including PLaMo Translate)
  or another OpenAI-compatible API. Set the source and target languages
  and supply the endpoint, model and API key as needed. For PLaMo, select
  the matching version, click Test connection / list models, then select
  a model or enter its ID.

  Click Enable translation to send eligible text on screen to the selected
  endpoint automatically. This can include names shown in the game. Remote
  translation needs an internet connection. Right-click text to translate
  it manually. Use Shift + right-click during message waits. INPUTMOUSEKEY
  gives the game priority. Translation leaves the original text, game
  input, button values and saves unchanged.

  - Drag the divider to resize the pane. In the Translation menu, use
    Hide translation pane or Show translation pane. Hiding it keeps
    translation running. Choose Stop translation to stop new requests.
  - Choose Detach translation pane to open a separate window. To dock it
    again, choose Reattach translation pane or close that window. This
    keeps the translation history intact. If the window is out of sight,
    choose Restore translation window position.
  - Translation appearance… lets you change the font, text size, text
    color and background color.

  Use an existing API key or enter a masked key for this session. Saving
  a key stores it in your Windows user environment or in an owner-only
  plain-text file in your Linux settings folder. The GUI asks before
  replacing a saved key. Other programs running as that user can read it.
  Official endpoints can use DEEPL_AUTH_KEY and OPENAI_API_KEY. Use a
  separate key for a custom endpoint.

EXTERNAL CLIENTS AND RECORDING

  The GUI talks to a separate runtime process over JSONL v2. Translation
  runs in its own process. The default for --jsonl-api is v1. For rendering
  and mouse input, use --jsonl-api --jsonl-version 2. Static checks
  (--check), input replay (--inputs) and standalone services run without
  opening the GUI.

  With a local server and model ready, run the translation service alone
  from the extracted runtime using the bundled example profile.

      python PyEmuera.pyz --translation-jsonl --profile examples/translation/local-plamo3.json

  Use the separate tools.reference_gui entry point in the extracted
  runtime for --record. The --gui option accepts only a game path and
  --debug. See docs/gui-jsonl.md for setup and recording, docs/gui-protocol.md
  for v2 and docs/translation-jsonl.md for the translation protocol.
  The source ZIP contains the v1 specification at docs/jsonl-api.md.

SAVES AND SETTINGS

  New saves go under .pyemuera/ in the game folder. PyEmuera shares
  emuera.config (main settings) and debug/debug.config (debug settings)
  with Emuera. Changed key macros go to macro.txt on GUI restart or exit.
  Saving the watch list writes debug/watchlist.csv. Closing the debugger
  saves the watch list and debug/console.log. The GUI exports logs to a
  .log file of your choice in the game folder (default emuera.log).

  The GUI stores its language and pane appearance in gui.json and saved
  translation settings in translation.json. The default directory is
  %APPDATA%/PyEmuera on Windows and ~/.config/PyEmuera on Linux.
  On Windows, Check_PyEmuera.bat checks whether a game can load and
  Diagnose_PyEmuera.bat starts the CLI with diagnostic logging. Both
  write to reports/ in the extracted runtime.

  For more details in Japanese, see HOW_TO_USE_ja.txt, KNOWN_ISSUES_ja.txt
  and CHANGELOG_ja.txt. PyEmuera-3.6.0-source.zip contains source and tests.
  https://github.com/Meistertech-JP/PyEmuera

  PyEmuera is licensed under the MIT License (LICENSE.txt).
  See THIRD_PARTY_NOTICES.txt for third-party terms.
