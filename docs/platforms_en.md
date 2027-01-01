# Platforms and runtime environments

This page summarizes the PyEmuera 3.6.0 environments accepted so far and the platform-specific limits established by source review. Acceptance applies to the configurations listed below; it is not a claim that every release, architecture or operating-system variant has been tested.

日本語版: [プラットフォームと実行環境](platforms_ja.md)。

## Verification status

| Environment | 3.6.0 verification |
|---|---|
| Windows 10 · CPython 3.12.10 | GUI/Tk, image updates, save/reload and `--diagnose` acceptance completed. |
| Windows 10 · PyPy 8.0.1 / Python 3.12.15 | GUI/Tk, image updates, save/reload and `--diagnose` acceptance completed. |
| Alpine Linux 3.24.4 (QEMU) · CPython 3.14.10 | GUI/Tk, image updates, save/reload and `--diagnose` acceptance completed. |
| Alpine Linux 3.24.4 (QEMU) · PyPy 8.1.1 / Python 3.12.15 | GUI/Tk, image updates, save/reload and `--diagnose` acceptance completed with the validation interpreter configured to use system Tcl/Tk 8.6.17. |
| Windows 11, macOS | Portability review of the source only. No tests on hardware. |
| Ubuntu, Android | No runs for this version. |

Formal regression case counts are maintained separately in the [developer guide](../README_DEVELOPERS_ja.md#製品の正式回帰). This table summarizes platform acceptance areas and omits test totals.

## Launch modes and optional components

The PyEmuera Python package targets Python 3.10 or later and declares no additional pip runtime dependencies in its [project configuration](../pyproject.toml#L10). This does not guarantee that optional Python modules or operating-system libraries are present in a particular Python build.

The terminal frontend can be selected explicitly with `--cli`. Startup detection checks whether standard input and output are terminals and, on Windows, also checks the console mode. See the [frontend selection code](../pyemuera/launch.py#L204).

The GUI uses a separate Tk host and requires Tkinter, compatible Tcl/Tk libraries, and a display. If importing or initializing Tk fails, an explicit GUI request reports an error; an implicit GUI launch can fall back to the CLI. See [GUI startup and fallback](../tools/reference_gui/__main__.py#L55). Use the CLI in a headless environment unless a working GUI stack has been established.

The optional `--diagnose` mode prints a JSON environment report to stdout in the standalone `.pyz` and a source checkout; a pip-only install lacks its report collector. Acceptance of the report format is separate from the report's `drawing.bitmap_route` (`GDI+` or `portable`): `drawing.draw_tested` remains `false`, so route reporting is not evidence that bitmap drawing succeeded. See [diagnostic collection](../tools/reference_gui/environment_report.py#L191) and [backend selection](../pyemuera/graphics_draw.py#L36).

## Operating-system paths in the implementation

### Windows

The Windows paths use Win32 APIs for console control, input, and NLS collation. Bitmap compositing selects GDI+ when `os.name == 'nt'`. See the [drawing dispatch](../pyemuera/graphics_draw.py#L36). This dispatch does not probe whether GDI+ is available at runtime. Windows 10 acceptance is limited to the CPython and tested PyPy configurations in the table; it does not establish acceptance on Windows 11 or every Windows configuration.

### Linux and macOS

Non-Windows bitmap compositing selects the portable implementation. See the [drawing dispatch](../pyemuera/graphics_draw.py#L36). Hosts that do not use the Windows NLS API use a compatibility implementation based on bundled data. See the [collation backend](../pyemuera/collation_windows.py#L78). Runtime acceptance on Alpine Linux 3.24.4 is limited to the two Python configurations in the table; it does not establish acceptance on every Linux distribution.

Linux and macOS GUI rendering and font resolution also depend on Tk, Tcl/Tk, and the system window environment. The GUI chooses from Tk's list of installed font families and falls back to Tk's default font if none of its candidates is available. See [GUI font selection](../tools/reference_gui/font_choice.py#L38). Finding a family by name does not verify that it renders every required glyph or that punctuation has the expected shape. In eight measured Linux Japanese-display cases, two Arial-related glyph differences remained; these are environment/font appearance differences, not evidence of Windows-identical rendering. For Japanese text, configure an installed Japanese-capable font in the operating system and choose an available family in PyEmuera's GUI settings. See the [GUI guide](gui-jsonl.md#menus-and-game-settings). Visual verification requires rendering on the target system.

Timed single-key terminal input uses `msvcrt` on Windows and `termios`, `tty`, and `select` elsewhere. See [timed key input](../pyemuera/console.py#L1004). Identifying a host as non-Windows does not prove that all POSIX terminal facilities are present. This input path needs separate verification on environments with different terminals or Python builds.

### Android

Android execution has not been verified. The CLI and basic runtime behavior have not been exercised on an Android device or guest.

The static review found a specific gap in metafile text rendering: font discovery searches Windows, macOS, and common Unix font directories. The Unix list does not include Android system font locations or the Termux prefix. See [font search paths](../pyemuera/metafile_font_freetype.py#L172). If fonts are available only in those Android locations, metafile text may not render. Font selection raises `Unsupported` when it cannot find a TrueType outline font. See [TrueType font selection](../pyemuera/metafile_fonts.py#L455).

The optional FreeType path also searches for the library under the names `libfreetype.so.6` and `libfreetype.6.dylib`. See [FreeType library loading](../pyemuera/metafile_font_freetype.py#L68). Compatibility with Android library names, ABIs, and locations has not been checked. These are implementation gaps to investigate before claiming Android image or metafile coverage; they are not evidence that Android support is complete.

On Alpine Linux 3.24.4, the bundled Tcl in the tested glibc-based PyPy 8.1.1 (Python 3.12.15) build failed to load with `fts_close: symbol not found`. Tk acceptance then succeeded using system Tcl/Tk 8.6.17 with a validation-only copy of that interpreter. This is a configuration-specific result; it does not make system Tcl/Tk a universal requirement or establish PyPy/Tk behavior on other distributions.

## Capability detection and its limits

- The drawing backend is selected by operating-system name. JSONL v2 hello may report the selected route in optional `image_backend`; this is not runtime feature detection or a drawing test. Whether an unavailable library or API falls back to another backend varies by feature.
- GUI font selection uses Tk's family list. It does not query Fontconfig or check glyph coverage character by character.
- Python's `zlib` module is used directly by runtime image paths. See [image handling](../pyemuera/graphics_file.py#L3). Check that the chosen Python build includes it.
- Save writes create a temporary file in the destination directory, flush and sync it, then call `os.replace`. See the [save path](../pyemuera/persistence.py#L266). Permissions, filesystem behavior, and application-storage restrictions still require platform-specific verification.
- Source-level dispatch alone cannot establish runtime behavior across CPU architectures, Tcl/Tk builds, terminal implementations, fonts, or image libraries.

This page describes accepted configurations and implementation limits. It does not claim support or guarantee execution on unverified operating systems, including Ubuntu and Android.
