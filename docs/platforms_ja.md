# プラットフォームと実行環境

PyEmuera 3.6.0で受入確認した実行環境と、ソース監査で確認したOS別の実装経路・制約を説明します。受入は下表の構成に限られ、すべてのリリース・CPUアーキテクチャ・OS派生版を試験したという意味ではありません。

English version: [Platforms and runtime environments](platforms_en.md).

## 確認状況

| 環境 | 3.6.0の受入確認 |
|---|---|
| Windows 10 · CPython 3.12.10 | 実Tk GUI、画像更新、保存・再読込、`--diagnose` の受入確認済み。 |
| Windows 10 · PyPy 8.0.1 / Python 3.12.15 | 実Tk GUI、画像更新、保存・再読込、`--diagnose` の受入確認済み。 |
| Alpine Linux 3.24.4 (QEMU) · CPython 3.14.10 | 実Tk GUI、画像更新、保存・再読込、`--diagnose` の受入確認済み。 |
| Alpine Linux 3.24.4 (QEMU) · PyPy 8.1.1 / Python 3.12.15 | 検証用コピーのTcl/Tkをsystem Tcl/Tk 8.6.17に設定した構成で、実Tk GUI、画像更新、保存・再読込、`--diagnose` の受入確認済み。 |
| Windows 11、macOS | ソースによる移植性監査のみ。実機未確認。 |
| Ubuntu、Android | 今回の実行確認なし。 |

正式回帰の件数は[開発者ガイド](../README_DEVELOPERS_ja.md#製品の正式回帰)を参照してください。この表はプラットフォーム受入の領域を示し、件数は重複掲載しません。

## 実行方法と任意機能

PyEmueraのPythonパッケージはPython 3.10以降を対象とし、追加のpip実行時依存を宣言していません。[プロジェクト設定](../pyproject.toml#L10)にある依存宣言は、Python処理系に含まれる任意モジュールやOSライブラリまで保証するものではありません。

端末版は `--cli` を明示して起動できます。CLIの起動判定は標準入力・標準出力が端末かを調べ、Windowsではさらにコンソールモードを確認します。[起動判定](../pyemuera/launch.py#L204)

GUIは別のTkホストを使います。Tkinter、対応するTcl/Tkライブラリ、表示先が必要です。Tkのimportまたは初期化に失敗したとき、明示GUI起動ではエラーを返し、暗黙のGUI起動ではCLIへ戻る経路があります。[GUI起動とフォールバック](../tools/reference_gui/__main__.py#L55) ヘッドレス環境ではGUIが利用できると仮定せず、CLIを選んでください。

任意の `--diagnose` は、単体 `.pyz` またはソースツリーで環境レポートを JSON として標準出力へ表示します。pipパッケージだけのインストールにはレポート収集機能が含まれません。レポート形式の受入と `drawing.bitmap_route`（`GDI+` または `portable`）の表示は別です。`drawing.draw_tested` は `false` であり、経路の通知はビットマップ描画の成功を示しません。[診断情報の収集](../tools/reference_gui/environment_report.py#L191) と[経路選択](../pyemuera/graphics_draw.py#L36)を参照してください。

## OSごとの実装経路

### Windows

Windowsではコンソール制御、入力、NLS照合にWin32 APIを使う経路があります。ビットマップ合成は `os.name == 'nt'` でGDI+を選びます。[描画経路](../pyemuera/graphics_draw.py#L36) これはGDI+の実行時可用性を調べる機能検出ではありません。Windows 10の受入は表に記載したCPythonと試験PyPyの構成に限られ、Windows 11やすべてのWindows構成を保証しません。

### LinuxとmacOS

Windows以外のビットマップ合成にはポータブル実装を選びます。[描画経路](../pyemuera/graphics_draw.py#L36) Windows NLS APIを使わない照合には同梱データに基づく互換実装を使います。[照合バックエンド](../pyemuera/collation_windows.py#L78) Alpine Linux 3.24.4の受入は表の2つのPython構成に限られ、他のLinuxディストリビューションの受入を意味しません。

Linux・macOSの画面表示とフォント解決はTk、Tcl/Tkおよびシステムのウィンドウ環境にも依存します。GUIはTkが列挙するフォントファミリーから候補を選び、該当候補がなければTkの既定フォントへ戻ります。[GUIフォント選択](../tools/reference_gui/font_choice.py#L38) ファミリー名が利用可能でも、全グリフがその書体で描画されることや、句読点の字形が正しいことまでは判定しません。Linuxの日本語表示8件を実測し、2件にArial由来の字形差が残りました。これは環境フォントによる見た目の差で、Windowsと同じ字形を保証しません。日本語を表示する場合は、OS側で日本語グリフを含むフォントを導入・有効化し、PyEmueraのGUI設定で利用可能なファミリーを選んでください。[GUIのメニューとゲーム設定](gui-jsonl_ja.md#メニューとゲームの設定) 実画面で対象の字形を確認してください。

対話端末の時間付きキー入力は、Windowsでは `msvcrt`、それ以外では `termios`、`tty`、`select` を使います。[時間付きキー入力](../pyemuera/console.py#L1004) 非Windows判定だけでPOSIX端末機能の存在を保証するわけではありません。端末種別やPythonビルドが異なる環境では、この入力経路を個別に確認する必要があります。

### Android

Android上での実行は未確認です。CLIの起動と基本処理が可能かどうかも、Androidゲストまたは実機で確かめていません。

静的監査で分かった制限として、メタファイル文字のTrueTypeフォント探索はWindows、macOS、その他Unix系の一般的なフォントディレクトリを列挙します。その他Unix系の一覧にはAndroidのシステムフォント位置やTermuxのprefix配下が含まれていません。[フォント探索パス](../pyemuera/metafile_font_freetype.py#L172) そのため、Androidでそれらの場所にのみフォントがある場合、メタファイル内の文字を描画できない可能性があります。フォント選択処理はフォントが見つからない場合に `Unsupported` を返します。[TrueTypeフォント選択](../pyemuera/metafile_fonts.py#L455)

FreeTypeを使う任意経路も `libfreetype.so.6` または `libfreetype.6.dylib` という名前でライブラリを探します。[FreeTypeライブラリ探索](../pyemuera/metafile_font_freetype.py#L68) Android用の共有ライブラリ名・ABI・配置で利用できるかは確認していません。これらはAndroid対応済みとの主張ではなく、Androidで画像・メタファイルを扱う際に調べる必要があるコード上の不足です。

Alpine Linux 3.24.4の試験PyPy 8.1.1（Python 3.12.15）では、同梱Tclのロード時に `fts_close: symbol not found` が発生しました。検証用コピーをsystem Tcl/Tk 8.6.17へ向けた構成で実Tkの受入に成功しました。この結果は試験したPyPy配布物と設定に限られ、system Tcl/Tkを一般的な必須依存とするものでも、他のAlpine/PyPy構成を保証するものでもありません。

## 機能検出と確認範囲

- 描画バックエンドはOS名で選択します。JSONL v2 hello の任意 `image_backend` は選択経路を通知しますが、実行時の機能検出や描画試験ではありません。ライブラリ/APIが利用できない場合に別バックエンドへ切り替わるかは、その機能ごとに異なります。
- GUIのフォント候補はTkのファミリー一覧を使い、Fontconfigの照会や文字ごとのグリフ被覆検査は行いません。
- Pythonの `zlib` は画像処理などの実行経路で直接使われます。[画像処理](../pyemuera/graphics_file.py#L3) Pythonの配布物にモジュールが含まれるかは、実行環境で確認してください。
- セーブ保存は同じディレクトリに一時ファイルを作り、flush・fsync後に `os.replace` します。[保存経路](../pyemuera/persistence.py#L266) 実際の権限、ファイルシステム、アプリ領域の制約はOSごとの実測が必要です。
- CPUアーキテクチャ、Tcl/Tkのビルド、端末、フォント、画像ライブラリを含むOS別の実行条件は、静的な分岐確認だけでは確定しません。

この文書は受入確認済みの構成と実装上の制約を説明します。Ubuntu・Androidなど未確認OSのサポート宣言や実行保証として使用しないでください。
