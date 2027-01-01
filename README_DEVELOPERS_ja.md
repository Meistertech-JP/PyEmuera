# PyEmuera 3.6.0 開発者向けガイド

このガイドは PyEmuera 3.6.0 を対象とします。ソース用 ZIP にはソースコード、単体テスト、試験データ、ビルド用スクリプトを収録します。正式回帰の測定後に同梱文書を更新したため、測定版と配布版の pyz の SHA-256 は異なります。実行コード、仕様データ、試験資産の一致を照合し、測定結果を引き継ぎました。

ゲームを遊ぶときは、バリアントの `ERB`・`CSV` と同じ階層に 3.6.0 の `PyEmuera.pyz` を置き、対話端末で `python PyEmuera.pyz` を実行します。Windows で `.pyz` が対応する Python に関連付けられていればダブルクリックでも起動できます。[正式 GUI の使い方](docs/gui-jsonl_ja.md)・[CLI リファレンス](docs/cli_ja.md)

以下のコマンドは、特に断りがなければ、`pyproject.toml` のあるソースのフォルダー（GitHubでcloneした場合も同じ）で実行します。Windows では `python` の代わりに `py -3` も使えます。

## 必要な Python

| 用途 | 必要なバージョン | 補足 |
| --- | --- | --- |
| ランタイム、CLI、JSONL サービス | 3.10 以上 | Tk は不要 |
| 正式 GUI | 3.10 以上と Tkinter、Tcl/Tk、画面表示環境 | 実際に使用する Python で `python -m tkinter` を確認 |
| pyz と配布 ZIP の作成 | 3.10 以上 | Python 標準ライブラリ |
| 正式回帰・テスト用スクリプト | 3.11 以上 | 実画面を使う試験には Tk 環境も必要 |
| Survey の再生・照会 | 3.10 以上 | 製品正式回帰の再生には 3.11 以上が必要 |
| wheel / sdist の作成、`pip install` | 3.10 以上と、ビルド用ツール（下記） | Pythonのパッケージング環境が必要 |

- バリアントの実行と単体テストには、Python 標準ライブラリ以外のパッケージは使いません。
- 単体テストと一部のスクリプトは `hashlib.file_digest`（3.11 以上）を使います。Python 3.10 で全テストを実行すると、配布用スクリプトのテストがエラーになり、`tomllib` を使うテストはスキップされます。これはテスト用の要件で、バリアントの実行には 3.10 で問題ありません。
- Python 3.15 以降は確認していません。
- 3.2.0 の基準測定では、Linux の PyPy に同梱された Tcl を読み込めず、システムの Tcl/Tk 8.6.17 を使って GUI を測定しました。`pypy3 -m tkinter` で起動を確認し、処理系と Tcl/Tk の版・構成を記録します。[3.2.0 の測定条件](dev/3.5.0/PERFORMANCE_ja.md)

## ディレクトリ構成

```
./
├─ pyemuera/              エンジン本体（Python パッケージ）
│  ├─ specs/              命令・関数・構文・変数の定義（JSON。実行時に読み込む）
│  └─ resources/          Windows 以外で使う日本語照合データと、その権利表示
├─ tests/                 単体テスト（unittest）
│  └─ fixtures/           テストの期待値と入力データ（本家・.NET Framework の測定結果を含む）
├─ verification/          テストと検証用スクリプトが読む、保存済みの測定結果
│  ├─ r50/native-arraysort/  本家 Emuera で ARRAYSORT を実行したときの原ログ
│  └─ b1/r51_test_ids.json   r51の3,296テストID（削除・改名の検出用）
├─ tools/                 ビルド・テスト・検証用スクリプト
│  ├─ reference_gui/       正式 GUI の実装と日英の表示文
│  └─ zipapp_inputs/       単体 pyz の入口
├─ examples/translation/   翻訳プロファイル例
├─ examples/smoke/        サンプルバリアント（テストでも使用）
├─ examples/zorkerb/      ZORKERB r30（Zork I・II の ERB 移植、同梱ライセンスあり）
├─ packaging/public/      公開ZIPの利用者向け文書・起動用バッチの原稿と、収録ファイルの選定規則
├─ licenses/              第三者のライセンス文書
├─ PyEmuera.pyz           テスト用 pyz（一部のテストが直接実行します）
├─ run_pyemuera.py        ソースから直接起動するためのスクリプト
├─ build_zipapp.py        pyz ビルドの互換スクリプト（tools/build_pyz.py と同じ処理）
├─ pyproject.toml         パッケージ設定（wheel / sdist / pip 用）
├─ README_DEVELOPERS_ja.md  この文書
└─ *.md / SOURCE_AUDIT_*.json  技術資料・権利表示など（一部を pyz に収録）
```

### 単体 pyz とプロセスの分担

`tools/zipapp_inputs/__main__.py` が `pyemuera.launch.entrypoint` を呼び、`pyemuera/launch.py` が起動方法を選びます。`tools/reference_gui/` は従来のモジュール名を保った正式 GUI の実装です。通常の起動に外部の `tools/` や `examples/` は必要ありません。

| 処理 | 入口と役割 |
| --- | --- |
| GUI | `tools/reference_gui/__main__.py` が Tk を初期化し、`GameClient` がウィンドウ、入力、ダイアログを管理します。表示言語と翻訳欄の配置・書式は `gui.json` に保存します。 |
| ゲーム | GUI が同じ Python と pyz を使い、ゲームの絶対パスと `--jsonl-api --jsonl-version 2` を渡して子プロセスを起動します。ランタイムが ERB、VM、表示履歴、描画命令、セーブを管理します。GUI は [JSONL v2](docs/gui-protocol_ja.md) で操作し、描画後に `frame.ack` を返します。 |
| 翻訳 | 接続確認や翻訳の有効化に合わせ、同じ pyz から `--translation-jsonl` で別の子プロセスを起動します。設定は `configure`、表示文は `observe`、手動翻訳は `submit` で渡します。翻訳の完了を待たずにゲームの描画と入力を処理します。 |

本家互換の通常設定 64 項目は 8 タブ、デバッグ設定 7 項目は別画面です。保存時にはランタイムが `emuera.config` または `debug/debug.config` を更新します。ウォッチ一覧は `debug/watchlist.csv`、コンソールログは `debug/console.log`、変更したマクロは `macro.txt` に保存されます。本家と共有するファイルを含むため、書き込みを試すときはバリアントの作業用コピーを使ってください。[設定の対照表](dev/3.5.0/SETTINGS_ja.md)・[アーキテクチャ](ARCHITECTURE_ja.md)

`PYEMUERA_CONFIG_HOME` で `gui.json` と翻訳設定 `translation.json` の共通の保存先を指定できます。Windows のキー保存先はこの指定で変わりません。通常のローカルプレイはオフラインで動作します。翻訳を有効にすると独立サービスが選択された表示文をプロファイルの接続先へ送信します。DeepL・OpenAI の公式接続先用のキーは GUI で既存値を使うか、今回だけ入力できます。明示的に保存したキーは、Windows ではユーザー環境変数、Linux では PyEmuera 設定フォルダー内の `translation-keys/` に保存します。既存値を置き換える前に確認します。[GUI の使い方](docs/gui-jsonl_ja.md)・[翻訳サービス仕様](docs/translation-jsonl_ja.md)

## ソースから直接実行する

```console
python run_pyemuera.py --gui "バリアントフォルダー"
python run_pyemuera.py --gui --debug "バリアントフォルダー"
python run_pyemuera.py --cli "バリアントフォルダー"
python run_pyemuera.py "バリアントフォルダー"
python run_pyemuera.py --help
```

引数なしの対話起動で GUI が既定になるのは単体 pyz だけです。`python run_pyemuera.py` と `python -m pyemuera` は引数なしで CLI に進みます。ゲームの位置引数だけを指定した場合も CLI です。静的検査、解析、入力再生、JSONL サービスはそれぞれの指定に従います。`--jsonl-api` の既定は [v1](docs/jsonl-api_ja.md) です。

ゲームを指定しない場合、GUI は起動ファイル（単体版では pyz）のあるフォルダー、作業フォルダーの順で `ERB` を探し、見つからなければフォルダー選択を開きます。CLI は作業フォルダーを優先します。標準入力・出力のリダイレクト時や、引数なしで Tk を初期化できないときは CLI に進みます。`--gui` はゲームのパスと `--debug` に対応し、リダイレクトや自動実行オプションとの併用はエラーになります。

**PyEmuera → CLI で再起動…** は、未保存の進行を失うことを確認してから、同じゲームを `--cli` で起動し直す操作です。`tools/reference_gui/cli_switch.py` で端末と処理系、入力待ちを確認し、元のランタイムが正常終了した後に CLI を起動します。VM の状態は引き継ぎません。

通信の記録・再生には `python -m tools.reference_gui "バリアントフォルダー" --engine PyEmuera.pyz --record session.jsonl` を使い、再生時は `--record` を `--replay` に替えます。ソースツリーで `--engine` を省略すると `run_pyemuera.py` を使います。

同梱サンプルを CLI で再生する例です。

```console
python run_pyemuera.py examples/smoke --inputs examples/smoke/replay.txt --no-wait
```

（実行すると `examples/smoke/.pyemuera/` が作られることがあります。）

## 単体テストを実行する

### 正式回帰（release）

本家の観測原票を照合するテストには Survey の展開先が必要です。環境変数 `SURVEY_REPO` に Survey のルートの絶対パスを設定して実行してください。

```console
python -X utf8 -B tools/run_final_tests_r47.py --pyz PyEmuera.pyz --suite release --out ../test-result/release.json
```

- ランナーは `--pyz` のアーカイブを優先し、エンジンと GUI を読み込みます。ビルド補助モジュールはソースツリーの `tools/` から補います。`test_r35_diagnostics` などは直下の `PyEmuera.pyz` を直接使います。変更を検証するときは、作業用コピーで直下の pyz と `--pyz` の指定を同じビルドに揃えてください。
- `tests/fixtures/public_suite/` の一覧で ID の削除・改名・重複を検出します。`--baseline-ids` を省略すると初期 3,384 件を使います。
- 3.1.0 の 3,947 件（`release` 3,925 件、`characterization` 22 件）に、`release-3.2.0-additions.json` の 365 件、`release-3.5.0-additions.json` の 133 件、`release-3.6.0-additions.json` の 38 件を加え、検出した全 ID と照合します。[正式回帰と別枠の内訳](#製品の正式回帰)
- 結果は `--out` の JSON（全テストID・成否・スキップ理由・失敗の詳細）と、同名の `.log`（詳細なログ）に保存されます。`--out` はこのフォルダーの外を指定することをおすすめします。
- 画面の最後に要約が表示され、`"successful": true` で終了コード 0 なら、選択したsuiteで失敗・エラーはありません。失敗・エラーが1件でもあれば終了コードは 1 です。SKIPの有無と理由は結果JSONで別に確認してください。
- テストはテストデータを UTF-8 として読みます。runner はUTF-8モードでの実行を確保し、子プロセスにも `PYTHONUTF8=1` を引き継ぎます。既に `-X utf8` などでUTF-8モードになっている場合は再起動せず、そのまま実行します。
- 全テストには数分かかります。途中で `[PyEmuera warning] ...` が多数表示されますが、テストが意図的に起こしている警告です。
- テストの実行中に `examples/smoke/.pyemuera/` などが作られることがあります。

### characterizationを別に実行する

```console
python -X utf8 -B tools/run_final_tests_r47.py --pyz PyEmuera.pyz --suite characterization --out ../test-result/characterization.json
```

この22件はPython内部のメソッド置き換え・呼び出し回数など、NativeのERB互換契約外の条件を記録します。元のテストID・本文を残して実行し、FAIL・ERRORはそのまま出力して終了コード1を返します。スキップ・xfailによって成功扱いにはしません。releaseの成否と混ぜず、元の失敗ログも保存してください。新規状態のsentinelを0とする検証はreleaseに含み、この22件には含めません。

全 4,483 件を実行するときは `--suite all` を指定します。これは省略時の動作で、`characterization` の失敗も集計に含まれます。通常の `unittest` による探索では展開したソース内の実装を使用します。

### 一部のテストだけを実行する

ソースの `pyemuera/` を使って、テストファイル単位で実行できます。Windows では、先に Python の UTF-8 モードを有効にしてください（コマンド プロンプト：`set PYTHONUTF8=1`、PowerShell：`$env:PYTHONUTF8=1`）。テストが起動する PyEmuera にも引き継がれるよう、`-X utf8` ではなく環境変数で指定します。

```console
python -B -m unittest discover -s tests -t tests -p "test_gui_distribution.py" -v
python -B -m unittest discover -s tests -t tests -p "test_350_launch*.py" -v
python -B -m unittest discover -s tests -t tests -p "test_350_switch.py" -v
python -m unittest discover -s tests -t tests -p "test_r50_arraysort.py"
python -m unittest discover -s tests -t tests -p "test_r50_*.py" -v
python -m unittest discover -s tests -t tests -p "test_survey_printdata53.py"
```

Windows のコマンド プロンプトで実行すると、入力処理を検査する一部のテストがキーボード入力を待って止まることがあります。標準入力を空にして実行してください（コマンド プロンプト：末尾に `< nul`、Linux：`< /dev/null`）。全テストの runner は、この処理を自動で行います。

### 単体テスト結果の確認

実行環境によってSKIP数が異なるため、結果のJSONにあるIDごとの結果・理由を確認してください。過去の開発リビジョンの集計を現在の実行結果として扱わないでください。

### 既知の不安定なテスト

割り込み処理を検証する `test_r45_windows_interrupts.WindowsInterruptR45.test_repeated_signal_during_cancellation_preserves_first_receipt` は、実行タイミングによってまれに失敗することがあります。r50・r51の反復試験では、それぞれ300回中2回の失敗を観測しました。SIGINTの配送とスレッド開始の競合が疑われますが、原因は確定しておらず、この版で割り込み処理は改修していません。

該当テストが失敗した場合は、最初の失敗ログを保存してから、対象テストを単独で再実行してください。再実行で成功しても、最初の失敗記録は残してください。対象を単独で実行する例：

```console
python -m unittest discover -s tests -t tests -p "test_r45_windows_interrupts.py" -k test_repeated_signal_during_cancellation_preserves_first_receipt -v
```

これは通常プレイの中断失敗率を示す値ではありません。実利用への影響がないとも断定していません。異なる失敗をこの既知事象にまとめず、最初の結果と再実行結果を分けて記録します。

### SAVE/LOADの保存観測を照合する（3.1.0開発版）

ソースルートから次のコマンドを実行すると、同梱した入力と期待値を使って、指定したpyzを検査できます。出力先はソースツリーの外に指定してください。

```text
python -X utf8 tools/replay_survey_save_load.py --all --run --pyz PyEmuera.pyz --output-root ../save-load-results
```

36ケースを38回実行します。破損したグローバルセーブの2ケースは、本家テキスト形式をEmuera1824+v24の保存観測、JSON形式をPyEmuera 3.0.0の保存観測と照合します。ケースごとの照合範囲は `tests/fixtures/survey-save-load/inputs/manifest.json` の `replay` にあります。各実行の `result.json` には使用したエンジン、入力のSHA-256、終了コード、比較項目ごとの結果が残ります。個別に再実行するときは `--all` を `--case ケースID` に置き換えてください。

## 製品の正式回帰

### 3.6.0 の試験対象

| 区分 | ID 数 | 内訳 |
| --- | ---: | --- |
| `release` | 4,461 | 3.5.0 の 4,423 件 ＋ 3.6.0 の追加 38 件 |
| `characterization` | 22 | Python 内部の挙動を調べる別枠 |
| `all` | 4,483 | 上記 2 区分の合計 |

[3.6.0 の回帰結果・適用範囲](COMPATIBILITY_ja.md) · [プラットフォーム別の確認](docs/platforms_ja.md) · [English](docs/validation.md)

Windows 10 は 4,451 件合格・10 件対象外、Alpine Linux は 4,431 件合格・30 件対象外です。両 OS で 4,421 件が合格し、失敗とエラーは各 0 件です。正式配布用に文書を更新し、実測版からコード・仕様・試験資産の同一性を確認して結果を引き継ぎます。

公開版を原バイトで再現するには、Windows 10 の CPython 3.12.10（zlib 1.3.1）または Alpine Linux の CPython 3.14.10（zlib 1.4）で、配布した source ZIP からビルドします。圧縮は DEFLATE のレベル 9 です。zlib-ng では展開内容が同じでもアーカイブのハッシュが異なることがあります。

### 前版の記録

3.5.0 の正式回帰では、Windows 10（CPython 3.12.10）で 4,413 件が合格し、10 件をスキップしました。Alpine Linux（CPython 3.14.10）では 4,393 件が合格し、30 件をスキップしました。どちらも失敗とエラーは 0 件です。両環境で合格したのは 4,383 件、片方でのみ対象となるのは 40 件です。測定時の pyz の SHA-256 は `e0a5f2a3e62880334901c2ff3f51b90ad8a015161993a309bf3dda7513868bf6` です。配布用 pyz では同梱文書を更新し、実行コードと仕様データの一致を確認しています。

3.2.0 との比較は退行検出に使い、本家互換性は Emuera の保存観測と照合します。[開発・受入計画](dev/3.5.0/README_ja.md)

Windows で本家の実行を伴う表示比較も含める場合は、`SURVEY_REPO` に Emuera Compatibility Survey の展開先または Git 作業ツリーを指定し、`PYEMUERA_NATIVE_DISPLAY_TEST=1` を設定してから実行してください。`vendor/emuera/Emuera1824-v24-with-notices.zip` を優先し、手元にない場合のみ Git の固定オブジェクトを読みます。ZIP と実行ファイルの両方を SHA-256 で照合します。

### 3.2.0 の測定結果

PyEmuera 3.2.0 の実測対象は pyz SHA-256 `72db890058df19c6b98e8571809231c1b1691dc6b86bbe04413088067ead0ea6` です。3.2.0 の配布版は文書を更新したためハッシュが異なります。実行コード、仕様データ、試験資産の同一性を確認し、以下の結果を 3.2.0 の配布版に引き継ぎました。

| 環境 | PASS | SKIP | FAIL | ERROR | 合計 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Windows 10 / CPython 3.12.10 | 4,279 | 11 | 0 | 0 | 4,290 |
| Alpine Linux / CPython 3.14.10 | 4,263 | 27 | 0 | 0 | 4,290 |

両方でスキップした本家の表示比較 1 件は、Windows の隔離デスクトップで単独実行して合格しました。表は元の一括実行の件数です。個々の理由は [Survey の再生手順](https://github.com/Meistertech-JP/Emuera-Compatibility-Survey/blob/v1.2.0/harness/playlists/README.ja.md)に従い、`regression --mode evidence` で参照できます。PyPy での実ゲームの確認や本家との比較は別の記録です。[確認した経路](docs/features_ja.md)

## GUI調査台帳と受入記録

[3.2.0 の GUI 調査台帳](dev/3.2.0/gui-inventory.jsonl) は、本家 v24 のソース箇所、責務、想定した操作と検証条件を対応付けた計画時の資料です。40 件の契約にある `product_acceptance: "PLANNED"` は計画を固定した時点の値です。提案した操作名と実際の公開メソッド名が異なる場合があります。

実装の確認には [v2 の公開仕様](docs/gui-protocol_ja.md) を、観測した結果には [3.2.0 の受入記録](dev/3.2.0/acceptance.jsonl) を参照してください。後者は初期ビルド（pyz `e821a080…`）での入力・描画領域、設定保存、デバッグ、メニューなどの確認記録です。台帳の `host.diagnostic` と `host.editor` の操作・通知と公開APIとの対応は [互換性資料](COMPATIBILITY_ja.md#参照-gui-の診断と外部エディター) にまとめました。

## pyz をビルドする

```console
python tools/build_pyz.py --out ../build/PyEmuera.pyz
python ../build/PyEmuera.pyz --version
python ../build/PyEmuera.pyz --gui "バリアントフォルダー"
```

- 生成した pyz の SHA-256 が表示されます。`--version` で版を確認し、検証記録にはハッシュも残します。
- `tools/build_pyz.py` の `GUI_FILES` と `PROFILES` は、GUI のモジュール、`ui_strings.json`、翻訳プロファイル 4 個の収録対象を定めます。追加・改名時は `packaging/public/source-files.txt` と `tests/test_350_launch_zipapp.py` も確認します。内蔵ファイルは `importlib.resources` で読み、ゲーム内に展開しません。Python と Tcl/Tk は実行環境のものを使います。
- ファイルの順序・日時・属性・圧縮条件を固定しているため、同じソースと同一のPython・圧縮実装・ビルド設定では同じバイト列の pyz ができます。pyz に自分自身の SHA-256 や生成日時は書き込みません。
- 配布 pyz の SHA-256 は、実行用 ZIP に付属するチェックサムで確認してください。
- 圧縮には Python に組み込まれた zlib を使用します。Python・zlibの実装が違うとZIP全体のSHA-256が変わる場合があります。内容の同一性を調べる場合は、pyzのメンバーごとのハッシュも確認してください。

### pyz に同梱される文書

次のファイルは pyz の中にも入るため、内容を変えると pyz の SHA-256 が変わります。

`LICENSE`、`README_ja.md`、`ARCHITECTURE_ja.md`、`COMPATIBILITY_ja.md`、`SOURCES.md`、`THIRD_PARTY_NOTICES.md`、`THIRD_PARTY_MS_NLS_NOTICE_ja.md`、`SOURCE_AUDIT_1824.json`、`SOURCE_AUDIT_1824_v24.json`、`licenses/` 以下

## 通常の Python パッケージとしてインストールする

仮想環境（venv）へのインストールをおすすめします。

```console
python -m venv ../venv
```

仮想環境を有効にします。

- Windows：`..\venv\Scripts\activate`
- Linux：`source ../venv/bin/activate`

インストールします。

```console
python -m pip install .
pyemuera --version
pyemuera "バリアントフォルダー"
```

- `pip install .` は、ビルドに setuptools 77 以上を使います。pip がこれを外部から取得する場合はインターネット接続が必要です。
- インストールされるのはエンジン（`pyemuera` パッケージ）と `pyemuera` コマンドです。命令定義（`specs/`）と照合データ（`resources/`）も含まれます。通常の wheel には `tools/reference_gui/` を収録しません。正式 GUI は単体 pyz またはソースツリーから起動します。

wheel と sdist を作る場合は、ビルド用ツール `build` を使います。

```console
python -m pip install build
python -m build --outdir ../dist
```

`../dist` に `.whl`（wheel）と `.tar.gz`（sdist）ができます。

```console
python -m pip install ../dist/pyemuera_experimental-3.6.0-py3-none-any.whl
```

インストールした PyEmuera で、文字列の並べ替えが本家の記録と一致するかを確認できます（インストールした仮想環境の Python で実行します。ソースの `pyemuera/` ではなく、インストールされたものを使って確認します）。

```console
python tools/verify_arraysort_native.py --installed --out ../arraysort-installed
```

## 配布物について

実行用 ZIP とソース用 ZIP は別の配布物です。次のコマンドは直下の `PyEmuera.pyz` を書き換えるため、ビルド専用の作業コピーで実行します。ソースと対応する pyz を作り、2種類の ZIP と SHA-256 一覧を生成できます。ZIP の出力先には、ソース外または `dist/` 配下の新しいディレクトリを指定します。

```console
python tools/build_pyz.py --out PyEmuera.pyz
python tools/build_release_archives.py --out ../release3-dist
```

生成物は `PyEmuera-3.6.0-runtime.zip`、`PyEmuera-3.6.0-source.zip`、単体の `PyEmuera.pyz`、`SHA256SUMS.txt`、ビルド記録 `BUILD_REPORT.json` です。`packaging/public/source-files.txt` でソース用 ZIP の収録対象を指定し、`tools/build_release_archives.py` の `runtime_files` で実行用 ZIP の構成を決めます。ビルダーは pyz 内の各ファイルをソースと照合します。

実行用 ZIP には、単体 pyz に加えて起動用バッチ、同梱ゲーム、利用案内、権利表示、モジュール起動用の GUI とプロファイル例も収録します。`docs/` から収録するのは GUI ガイド、JSONL v2 仕様、翻訳仕様の日英 6 ファイルです。`test_gui_distribution.py` はこの 6 ファイルのリンク先が実行用 ZIP に含まれるかを検査します。

`tools/assemble_public.py` と `packaging/public/selection.json` は、旧来の一体型ZIPを作る互換ツールです。現在の正式な分割配布物には使用しません。

## 補助スクリプト（tools/）

| ファイル | 内容 | 必要な環境 |
| --- | --- | --- |
| `build_pyz.py` | pyz のビルド | Python 3.10 以上 |
| `build_release_archives.py` | 実行用・ソース用ZIPとSHA-256一覧の生成 | Python 3.10 以上 |
| `run_final_tests_r47.py` | 全テストの実行と記録 | Python 3.11 以上 |
| `assemble_public.py` | 公開ZIPの生成 | Python 3.10 以上 |
| `verify_arraysort_native.py` | 文字列 ARRAYSORT を、本家 Emuera の保存済み原ログ（6 条件と 32 条件）と比較 | Python 3.10 以上 |
| `replay_new_framework_r49.py` | 互換照合の比較結果・並べ替えを、保存済みの .NET Framework 測定結果と比較 | Python 3.10 以上 |
| `*.cs` | .NET Framework / Windows の比較・並べ替えを測定するプログラム（期待値の作成に使ったもの） | Windows、.NET Framework 4.8 の `csc.exe` |
| そのほかの `.py` | テストが読み込む補助モジュール（過去の検証で使った比較・梱包処理） | テストから使用 |

```console
python tools/verify_arraysort_native.py --pyz PyEmuera.pyz --out ../arraysort-check
python tools/replay_new_framework_r49.py --out ../collation-replay.json
```

- `verify_arraysort_native.py` は、既定の照合（Windows では OS、それ以外では互換実装）と、互換実装を強制した場合の両方を実行し、`summary.json` に実行した OS を記録します。Windows で互換実装を強制した結果は、Linux での実行結果の代わりにはなりません。
- `replay_new_framework_r49.py` は互換実装を使います。結果と終了コードは実行した版の記録で確認してください。比較結果の記録では、実行した版とfixtureを必ず明示してください。
- `.cs` の測定プログラムは、ビルドやテストには必要ありません。各ファイル冒頭のコメントにコンパイル方法があります。生成した実行ファイルは配布していません。

## 3.6.0 の変更と検証方法

- `pyemuera/runtime.py` と `reference_functions.py` はスカラーと一次元配列の参照で重複する作業を減らします。添字の評価、境界検査、未設定時の値や例外、参照先への書き込みは既存の契約に従います。`load_arguments.py` では宣言型の探索を必要な範囲に絞っています。
- `tools/reference_gui/font_choice.py` は Tk のインスタンスごとに書体を調べます。ゲームの表示には `font.language` の情報を使い、メニューと翻訳欄にはそれぞれの設定を使います。[JSONL v2](docs/gui-protocol_ja.md)
- `tools/reference_gui/save_options.py` は正規化した絶対パスの SHA-256 をファイル名に使い、ゲームごとの設定をユーザー設定の `save-options` に保存します。ゲームを移すと別設定になります。保存形式をランタイムに伝えるのは次回起動時です。
- GUI で実行環境レポートを開くと、実際の書体と通信方式を確認できます。端末では `python PyEmuera.pyz --diagnose` で JSON を出力します。問い合わせの前に内容を確認してください。レポートは自動送信されません。

性能を比較するときは、同じ負荷、画像、入力、処理系、表示条件で実行順を入れ替えます。起動から終了までと VM 内、GUI のフレーム提示から描画後の応答までを分けます。判定には本家の観測を使い、3.5.0 との比較は退行の検出に使います。以前のアーキテクチャ文書と測定記録は記載された版の資料です。

## 3.5.0 のランタイム変更

読み込み時の `load_reachability.py` は、字句解析エラーを許容する関数参照調査で、展開後の式に `(` がない場合の字句解析を省きます。厳密な解析が必要な FORM の断片は引き続き検査します。`runtime.py` は通常のローカル変数の検索を短くし、初期化中や REF などは従来の検索を使います。`expr.py` は式ノードの種類を判定する順序を変更し、除算・剰余の右辺先行や論理演算の短絡を維持します。

[候補ごとの測定条件と結果](dev/3.5.0/P2_ja.md)は個々の変更を調べるための記録です。最終候補の起動時間、ゲーム進行、画面描画の評価は分けて扱います。

3.5.0 の読込・実行時の軽量化は `load_reachability.py`、`runtime.py`、`expr.py` の責務境界内で行います。式の評価順、副作用、初期化中や REF 経由の変数解決は別の経路として保持します。GUI画像の `asset.delta` は RGBA8 の世代差分、単色画素表現、CRC32 と完全画像へのフォールバックを扱い、`asset.zlib` はクライアントが明示した場合の読出しチャンク圧縮です。Tk 側の画像参照寿命も更新頻度に応じて管理します。詳細は [GUI wire protocol](docs/gui-protocol_ja.md)を参照してください。

## 3.0.0 の変更範囲

- 変数・参照・添字に対する重複した検査を減らしました。実行時間の変化はバリアントや経路によって異なります。
- raw文字列代入では、リテラル部分の境界にあるASCII空白を本家に合わせて処理し、全角空白（U+3000）と展開値の空白を保持します。
- 新規状態の `NEXTCOM`・`PREVCOM` は0です。`BEGIN TRAIN` で-1になる動作とは区別しています。
- `SAVEDATA` は保存成功時に `RESULT` を上書きしません（引数評価による変更は維持します）。
- システムメニューでは入力した文字列をそのまま一度だけ表示し、不正な入力では再入力を求めます。

## 互換性の検証方針

- 開発では Emuera1824+v24 の意味論を優先します。ERB から読み取る戻り値・変数・描画状態、診断の順序、利用者の操作結果を対象とし、保存した本家の観測と照合します。
- 新機能を含め、対応プラットフォームと標準ライブラリで動く構成を維持します。OS 固有の高速経路を追加する場合は、他の対応環境に必要な代替経路を設け、利用者が同じ機能を使えることを確かめます。
- 参照対象は Emuera1824+v24 です。期待値は、本家ソースの読み取り、本家 Emuera の実行結果、.NET Framework の実測から作り、種類を区別して扱います（`COMPATIBILITY_ja.md`）。
- 期待値をエンジンの出力から作り直すことはしません。互換性の修正では、本家の実測と推定モデルを区別し、根拠となる資料を `SOURCES.md` に記録します。
- 本家と異なる挙動を意図的に選んだ箇所や、未対応の機能は、成功を装わずにエラーとして扱います。
- テストの成功は、すべてのバリアントでの互換性を意味しません。

## リリース受入

- 同じ候補を Windows と Linux で実行し、両方に適用できる正式回帰、CLI、JSONL、GUI の操作を環境ごとに判定します。GUI は実際の Tk ウィンドウを使い、描画、入力、画面遷移を観測します。各環境のエンジン・実行環境・入力・原票を記録します。
- 実装の確認、実行、目的の結果の観測を区別します。未実装・未実行・観測不足は未達として記録し、SKIP には適用外となる具体的な理由を付けます。画素や戻り値の差を許容する場合は、根拠と影響を示して利用者側の承認を得ます。
- 検証範囲を固定し、同じ条件で確認済みの原票を再利用します。変更や異なる実行環境のために必要な受入は対象に含めます。意味論・対応環境・受入基準を変更する場合は、所有者の明示承認を得ます。

## 既知の制限

- 文字列の照合は、Windows では OS の NLS API（`CompareStringEx`）を、それ以外では互換実装（`pyemuera/collation_portable.py`、`collation_jamo.py`）を使います。3.1.0 以前に測定した Windows 10、ja-JP、NLS 0x60305 の Jamo 比較 36,864 方向では、互換実装と保存された .NET Framework の測定結果が 36,864/36,864 で一致しました。この測定範囲外や他の Windows・NLS 環境での完全互換は保証しません。比較の一致は全ての並べ替え結果の一致を意味しません。
- 利用者が照合方式を切り替える設定はありません。
- 過去版の Windows 手動確認では、IMEを使った日本語入力、およびWindows Terminal（ConPTY）上での入力・中断が正常に動作することを確認しています。すべてのIME製品・バージョン・設定の組み合わせを網羅したものではありません。
- macOSでの動作は確認していません。
- 時刻取得処理は固定時計、日付・秒境界、結果書き込み順序を試験しています。`test_r40_flow_commands.R40FlowCommands.test_gettime_component_boundary_and_write_order` と `test_gettime_result_write_failure_prevents_eighth_sample` が対応する試験です。`GETTIMES()`の書式は `test_source_functions_a7.SourceFunctionsA7.test_gettimes_shape` で確認します。本家とPyEmueraの実時計を同期させたすべての境界での厳密な値比較を確認したものではありません（`COMPATIBILITY_ja.md`）。

## 検証用メタデータを生成する

`tools/build_release_status.py --tests 結果.json --out ../CAPABILITIES.json` で現行ソースと実行結果からメタデータを生成します。複数環境の結果には `--tests` を繰り返します。正式版の受入は別の最終検証記録に基づいて判定します。`--beta-accepted` は旧Beta用であり、正式版の合格判定には使いません。これはリリースの検証メタデータで、過去版の `CAPABILITIES.json` や歴史的な監査・ゲート記録を現行結果として流用しません。受入の判定は公開操作が済んだことを意味しません。

## 開発中の式評価器を比較する

既定の式評価器は `legacy` です。開発候補の `closures` は、ASTの構造を通常のPythonクロージャへ変換します。Pythonのコード生成・実行機能へERBを渡しません。

```text
python -m pyemuera バリアントフォルダー --expression-backend legacy
python -m pyemuera バリアントフォルダー --expression-backend closures
```

`PYEMUERA_EXPRESSION_BACKEND` 環境変数でも選択できます。明示したCLI引数が優先されます。比較には、同じ初期ファイル・入力・乱数条件を持つ別々のプロセスを使ってください。副作用のある式を一つのVMで二重実行しても差分検証にはなりません。

クロージャの表はVMごとにASTの同一性で管理し、値・変数の参照先・配列寸法・LOCAL/REF・キャラクター添字を保持しません。複合代入の構造を再利用しても、既存の定数処理、参照解決、検査、部分更新は毎回行います。構造だけの表は有界で、値のリセットやロード後も以前の値を返すことはありません。

評価順序の基準は旧評価器です。除算・剰余の右辺先行とゼロ検査、論理演算の短絡、単項マイナスの2回評価を維持します。未実行の分岐を変換時に評価しません。既定の評価器は `legacy` を維持します。

## ファイル名の rNN / aN について

テスト・ツール・テストデータのファイル名にある `r43`、`a8` などは、その機能や測定を追加した開発段階の番号です。テストIDの互換性を保つため、名前は変更していません。`Oracle` は本家や .NET Framework で測定した期待値、`Holdout` は照合モデルの調整に使わずに後から評価した測定集合を指します。

## 出典とライセンス

- PyEmuera 本体は MIT License（`LICENSE`）です。
- 第三者の権利表示はソースの `THIRD_PARTY_NOTICES.md` と実行用 ZIP の `THIRD_PARTY_NOTICES.txt` にあります。
- `tests/fixtures/r44_native_diagnostics/` には、テストで原文と照合するため、Emuera のソースファイル 5 点を改変せずに収録しています。これらは PyEmuera の MIT License ではなく、Emuera のライセンス（`licenses/Emuera1824.txt`）に従います。
- 文字列の照合順序に使うデータは Microsoft の公開データを元にしています（`THIRD_PARTY_MS_NLS_NOTICE_ja.md`）。この文字列照合データの生成スクリプトは配布物に含まれていません。
- CMYK・YCCK JPEG の表示色には、Windows の色変換 API の入出力を独立に測定した較正データを使います。ソース ZIP に同梱したツールで再生成できます。[較正の再現手順](docs/cmyk-calibration_ja.md)
- 参照した資料は `SOURCES.md` にあります。テストデータにバリアント本体やバリアントの文章は含まれていません。
