PyEmuera 3.2.0 (Pamyura)
==============================================================

PyEmuera runs Emuera variants (ERB, ERH and CSV) in a text terminal.
It is an independent Python runtime based on Emuera1824+v24 behavior.
Use it to play games, develop variants, replay inputs and connect tools.

QUICK START

  Install Python 3.10 or later and extract PyEmuera-3.2.0-runtime.zip.
  On Windows, drag a variant folder containing ERB and CSV onto
  Start_PyEmuera.bat. To start from a terminal, run:

      python PyEmuera.pyz "variant-folder"

  Use python3 if needed.

BUNDLED GAMES

  ZORKERB r30 includes ERB ports of Zork I and II. Double-click
  ZORKERB-I.bat or ZORKERB-II.bat on Windows. From the extracted
  runtime directory you can also select the game by folder:

      python PyEmuera.pyz ZORKERB-I
      python PyEmuera.pyz ZORKERB-II

  Enter 0 at the title screen to start a new game. In-game commands
  are in English. For licenses and sources, see LICENSE,
  THIRD_PARTY_NOTICES.md, licenses/ and docs/SOURCES.md under zorkerb/.
  Upstream release: https://github.com/Meistertech-JP/ZORKERB/releases/tag/r30

  The guides under zorkerb/ describe the standalone r30 release.
  Use the commands above for PyEmuera 3.2.0. The checksum file
  zorkerb/SHA256SUMS.txt describes the original r30 bundle, including
  its PyEmuera-3.0.0.pyz and its original launchers. To verify this
  runtime ZIP's contents, use SHA256SUMS.txt at the extracted root.

  To replay the bundled Pamyura Walkbook sample:

      python PyEmuera.pyz sample --inputs sample/replay.txt --no-wait

PYPY

  PyPy with Python 3.10 or later can also run PyEmuera. Its JIT can
  speed up calculation-heavy ERB programs and loops.

      pypy3 PyEmuera.pyz "variant-folder"

SMARTPHONE TERMINALS

  Use the same pyz as on a PC with a Python 3.10 or later terminal app.
  Run the python or python3 command under Quick Start. The app needs
  access to the variant files and permission to write saves.

GUI AND TRANSLATION

  python -m tools.reference_gui "variant-folder" --engine PyEmuera.pyz

  See docs/gui-jsonl.md for startup and translation profiles.

CHANGES IN 3.1.0

  This release includes compatibility fixes for saving and loading,
  changes to initialization, expression evaluation and loops, and a
  JSONL API for reading state, choices and variables and sending input.
  Start the API with --jsonl-api. The CLI handles some internal bitmap
  and sprite operations and displays text. GUI rendering, GUI mouse
  input and audio are outside the CLI's scope.

  New saves go under .pyemuera in the variant folder.
  On Windows, Check_PyEmuera.bat checks whether a variant can load and
  Diagnose_PyEmuera.bat starts it with diagnostic logging. For details
  see HOW_TO_USE_ja.txt and KNOWN_ISSUES_ja.txt (Japanese).

  Source and tests are distributed in PyEmuera-3.2.0-source.zip.
  https://github.com/Meistertech-JP/PyEmuera

  PyEmuera is licensed under the MIT License (LICENSE.txt).
  See THIRD_PARTY_NOTICES.txt for third-party terms.
